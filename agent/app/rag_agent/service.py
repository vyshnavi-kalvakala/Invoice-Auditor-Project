"""Typed RAG query service: Redis answer cache around the LangGraph RAG pipeline."""

import asyncio
import logging
import uuid

from pydantic import ValidationError

from app.contracts.a2a import generate_id
from app.contracts.errors import AgentError
from app.contracts.rag import (
    RagAgentRequest,
    RagAgentResponse,
    RagQueryRequest,
    RagQueryResult,
)
from app.guardrails.policy import GuardrailViolation, check_user_input, redact_pii
from app.observability import langgraph_config, observed_span, update_span_output
from app.rag_agent.scope import OUT_OF_SCOPE_ANSWER, is_invoice_query

logger = logging.getLogger(__name__)


def run_rag_query(payload: RagQueryRequest) -> RagQueryResult:
    thread_id = f"invoice-query-{payload.invoice_id}-{uuid.uuid4()}"
    with observed_span(
        "rag-query", input=payload, session_id=thread_id, tags=["rag-query"],
    ) as span:
        result = _run_rag_query(payload, thread_id)
        update_span_output(span, result)
        return result


def _run_rag_query(payload: RagQueryRequest, thread_id: str) -> RagQueryResult:
    from app.connections.checkpointer import get_checkpointer
    from app.rag_graph.processing_graph import build_rag_query_graph
    from app.services.query_cache import cache_answer, generate_cache_key, get_cached_answer

    cache_key = generate_cache_key(query=payload.query, invoice_id=payload.invoice_id)
    try:
        cached = get_cached_answer(cache_key)
        if cached is not None:
            return RagQueryResult(
                answer=cached["answer"],
                rag_metrics=cached.get("rag_metrics"),
                evaluation_passed=True,
                cache_hit=True,
            )
    except Exception:
        logger.exception("Redis cache lookup failed")

    with get_checkpointer() as checkpointer:
        state = build_rag_query_graph(checkpointer=checkpointer).invoke(
            {
                "query": payload.query,
                "invoice_id": payload.invoice_id,
                "session_id": thread_id,
                "retry_count": 0,
                "evaluation_passed": False,
                "manual_review_required": False,
            },
            config=langgraph_config(
                {"configurable": {"thread_id": thread_id}},
                session_id=thread_id,
                tags=["rag-query"],
            ),
        )

    answer = state.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("The RAG graph did not return an answer")
    answer, redactions = redact_pii(answer)
    metrics = state.get("rag_scores")
    passed = state.get("evaluation_passed") is True
    if passed:
        try:
            cache_answer(
                cache_key=cache_key, answer=answer,
                invoice_id=payload.invoice_id, rag_metrics=metrics,
            )
        except Exception:
            logger.exception("Redis cache write failed")
    return RagQueryResult(
        answer=answer,
        rag_metrics=metrics,
        rag_average_score=state.get("rag_average_score"),
        evaluation_passed=passed,
        manual_review_required=bool(
            state.get("manual_review_required") or state.get("guardrail_blocked")
        ),
        redactions=redactions,
        guardrail_flags=list(state.get("guardrail_flags") or []),
    )


def failed_response(task_id: str, correlation_id: str, code: str, message: str, retryable: bool = False):
    return RagAgentResponse(
        task_id=task_id,
        correlation_id=correlation_id,
        status="failed",
        errors=[AgentError(code=code, message=message, retryable=retryable)],
    )


async def process_rag_message(message: str) -> RagAgentResponse:
    try:
        request = RagAgentRequest.model_validate_json(message)
    except ValidationError as error:
        return RagAgentResponse(
            task_id=generate_id(),
            correlation_id=generate_id(),
            status="failed",
            errors=[AgentError(
                code="INVALID_AGENT_REQUEST",
                message="The A2A message does not match the RAG request contract.",
                details={"validation_errors": error.errors(include_input=False)},
            )],
        )

    if request.requesting_agent != "main_orchestrator":
        return failed_response(
            request.task_id, request.correlation_id,
            "UNAUTHORIZED_CALLER", "Only the Main Orchestrator may call this agent.",
        )

    if request.invoice_id is not None and request.payload.invoice_id not in (None, request.invoice_id):
        return failed_response(
            request.task_id, request.correlation_id,
            "INVOICE_ID_MISMATCH", "Invoice identities do not match.",
        )

    try:
        question = check_user_input(request.payload.query)
    except GuardrailViolation as violation:
        return RagAgentResponse(
            task_id=request.task_id,
            correlation_id=request.correlation_id,
            status="failed",
            errors=[AgentError(
                code="GUARDRAIL_BLOCKED",
                message="The question was blocked by the input guardrails.",
                details={"reasons": violation.reasons},
            )],
        )

    try:
        if not await asyncio.to_thread(is_invoice_query, question):
            return RagAgentResponse(
                task_id=request.task_id,
                correlation_id=request.correlation_id,
                status="completed",
                result=RagQueryResult(answer=OUT_OF_SCOPE_ANSWER, evaluation_passed=True),
            )
        result = await asyncio.to_thread(
            run_rag_query, request.payload.model_copy(update={"query": question}),
        )
    except Exception:
        logger.exception("RAG query failed")
        return failed_response(
            request.task_id, request.correlation_id,
            "RAG_QUERY_FAILED", "The RAG query failed.", retryable=True,
        )
    return RagAgentResponse(
        task_id=request.task_id,
        correlation_id=request.correlation_id,
        status="completed",
        result=result,
    )
