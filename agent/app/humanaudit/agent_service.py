"""Typed boundary for the Human Audit ADK agent."""

import asyncio
import logging

from pydantic import ValidationError

from app.contracts.a2a import AgentRequest, AgentResponse
from app.contracts.errors import AgentError
from app.contracts.human_audit import HumanAuditRequest, HumanAuditResult
from app.humanaudit.service import HumanAuditCoordinator


HumanAuditAgentRequest = AgentRequest[HumanAuditRequest]
HumanAuditAgentResponse = AgentResponse[HumanAuditResult]


def run_review(request: HumanAuditAgentRequest) -> dict:
    return HumanAuditCoordinator().invoke({
        **request.payload.model_dump(mode="json"),
        "thread_id": request.thread_id,
        "correlation_id": request.correlation_id,
    })


async def process_human_audit_message(message: str) -> HumanAuditAgentResponse:
    try:
        request = HumanAuditAgentRequest.model_validate_json(message)
    except ValidationError:
        return HumanAuditAgentResponse(
            task_id="invalid-human-audit-request",
            correlation_id="invalid-human-audit-request",
            status="failed",
            errors=[AgentError(code="INVALID_AGENT_REQUEST", message="Invalid Human Audit request.")],
        )

    if request.requesting_agent != "main_orchestrator":
        return HumanAuditAgentResponse(
            task_id=request.task_id, correlation_id=request.correlation_id, status="failed",
            errors=[AgentError(code="UNAUTHORIZED_CALLER", message="Only the Main Orchestrator may call this agent.")],
        )

    if request.invoice_id is not None and request.invoice_id != request.payload.invoice_id:
        return HumanAuditAgentResponse(
            task_id=request.task_id, correlation_id=request.correlation_id, status="failed",
            errors=[AgentError(code="INVOICE_ID_MISMATCH", message="Invoice identities do not match.")],
        )

    try:
        state = await asyncio.to_thread(run_review, request)
        result = HumanAuditResult.model_validate({
            name: state[name] for name in HumanAuditResult.model_fields if name in state
        })
    except Exception:
        logging.getLogger(__name__).exception("Human Audit workflow failed")
        return HumanAuditAgentResponse(
            task_id=request.task_id, correlation_id=request.correlation_id, status="failed",
            errors=[AgentError(
                code="HUMAN_AUDIT_FAILED",
                message="Human review failed. Feedback may already have been recorded; check before resubmitting.",
                retryable=False,
            )],
        )

    return HumanAuditAgentResponse(
        task_id=request.task_id, correlation_id=request.correlation_id,
        status="completed", result=result,
        warnings=[result.index_error] if result.index_error else [],
    )