"""Typed service used by the ADK Main Orchestrator Agent tool."""

import asyncio
import logging

from pydantic import ValidationError

from app.contracts.a2a import AgentRequest, AgentResponse
from app.contracts.errors import AgentError
from app.contracts.orchestration import OrchestrationRequest, OrchestrationResult
from app.contracts.rag import RagAgentRequest, RagAgentResponse
from app.humanaudit.agent_service import HumanAuditAgentRequest, HumanAuditAgentResponse
from app.orchestrator_agent.service import build_main_orchestrator


OrchestrationAgentRequest = AgentRequest[OrchestrationRequest]
OrchestrationAgentResponse = AgentResponse[OrchestrationResult]

# The LLM must echo the tool output, and the full state is too large for it to copy reliably.
full_responses: dict[str, OrchestrationAgentResponse] = {}


async def process_rag_query_message(message: str) -> RagAgentResponse:
    """Forward a question to the RAG Agent over A2A."""
    try:
        request = RagAgentRequest.model_validate_json(message)
    except ValidationError:
        return RagAgentResponse(
            task_id="invalid-rag-request",
            correlation_id="invalid-rag-request",
            status="failed",
            errors=[AgentError(
                code="INVALID_AGENT_REQUEST",
                message="The RAG request contract is invalid.",
            )],
        )
    try:
        return await asyncio.to_thread(build_main_orchestrator().answer_query, request)
    except Exception:
        logging.getLogger(__name__).exception("RAG delegation failed")
        return RagAgentResponse(
            task_id=request.task_id,
            correlation_id=request.correlation_id,
            status="failed",
            errors=[AgentError(
                code="RAG_DELEGATION_FAILED",
                message="The RAG Agent could not be reached.",
                retryable=True,
            )],
        )


async def process_human_audit_delegation(message: str) -> HumanAuditAgentResponse:
    """Forward a human correction to the Human Audit Agent over A2A."""
    try:
        request = HumanAuditAgentRequest.model_validate_json(message)
    except ValidationError:
        return HumanAuditAgentResponse(
            task_id="invalid-human-audit-request",
            correlation_id="invalid-human-audit-request",
            status="failed",
            errors=[AgentError(
                code="INVALID_AGENT_REQUEST",
                message="The human audit request contract is invalid.",
            )],
        )
    try:
        return await asyncio.to_thread(build_main_orchestrator().review_invoice, request)
    except Exception:
        logging.getLogger(__name__).exception("Human audit delegation failed")
        return HumanAuditAgentResponse(
            task_id=request.task_id,
            correlation_id=request.correlation_id,
            status="failed",
            errors=[AgentError(
                code="HUMAN_AUDIT_DELEGATION_FAILED",
                message="The Human Audit Agent failed. Feedback may already be saved; check before resubmitting.",
                retryable=False,
            )],
        )


async def process_orchestration_message(message: str) -> OrchestrationAgentResponse:
    try:
        request = OrchestrationAgentRequest.model_validate_json(message)
    except ValidationError:
        return OrchestrationAgentResponse(
            task_id="invalid-orchestration-request",
            correlation_id="invalid-orchestration-request",
            status="failed",
            errors=[AgentError(
                code="INVALID_AGENT_REQUEST",
                message="The orchestration request contract is invalid.",
            )],
        )

    try:
        payload = request.payload
        state = await asyncio.to_thread(
            build_main_orchestrator().invoke,
            {
                "file_path": payload.file_path,
                "file_checksum": payload.file_checksum,
                "metadata_path": payload.metadata_path,
                "thread_id": request.thread_id,
            },
        )
    except Exception:
        logging.getLogger(__name__).exception("Orchestration workflow failed")
        return OrchestrationAgentResponse(
            task_id=request.task_id,
            correlation_id=request.correlation_id,
            status="failed",
            errors=[AgentError(
                code="ORCHESTRATION_FAILED",
                message="The invoice orchestration workflow failed.",
                retryable=True,
            )],
        )

    return OrchestrationAgentResponse(
        task_id=request.task_id,
        correlation_id=request.correlation_id,
        status="completed",
        result=OrchestrationResult(state=state),
    )
