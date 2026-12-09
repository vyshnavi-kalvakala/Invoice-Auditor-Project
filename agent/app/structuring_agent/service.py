"""Typed invoice-structuring service."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import ValidationError

from app.contracts.a2a import AgentRequest, AgentResponse, generate_id
from app.contracts.errors import AgentError
from app.contracts.structuring import StructuringRequest, StructuringResult


StructuringAgentRequest = AgentRequest[StructuringRequest]
StructuringAgentResponse = AgentResponse[StructuringResult]
Structurer = Callable[[StructuringRequest], Awaitable[StructuringResult]]


async def structure_with_existing_pipeline(
    request: StructuringRequest,
) -> StructuringResult:
    """Structure through the Structuring Agent's MCP tool server."""
    from app.structuring_agent.mcp_client import structure_invoice_via_mcp

    return await structure_invoice_via_mcp(request)


async def process_structuring_request(
    request: StructuringAgentRequest,
    *,
    structurer: Structurer = structure_with_existing_pipeline,
) -> StructuringAgentResponse:
    try:
        result = await structurer(request.payload)
    except (asyncio.TimeoutError, TimeoutError):
        return failed_response(request, "STRUCTURING_TIMEOUT", "Invoice structuring timed out.", True)
    except (ConnectionError, OSError):
        return failed_response(request, "STRUCTURING_UNAVAILABLE", "The structuring service is unavailable.", True)
    except ValidationError:
        return failed_response(request, "INVALID_STRUCTURING_RESULT", "The structuring result did not match its contract.", True)
    except Exception:
        return failed_response(request, "STRUCTURING_FAILED", "Invoice structuring failed.", True)
    return StructuringAgentResponse(
        task_id=request.task_id,
        correlation_id=request.correlation_id,
        status="completed",
        result=result,
    )


def failed_response(request, code: str, message: str, retryable: bool):
    return StructuringAgentResponse(
        task_id=request.task_id,
        correlation_id=request.correlation_id,
        status="failed",
        errors=[AgentError(code=code, message=message, retryable=retryable)],
    )


async def process_a2a_message(
    message: str,
    *,
    structurer: Structurer = structure_with_existing_pipeline,
) -> StructuringAgentResponse:
    try:
        request = StructuringAgentRequest.model_validate_json(message)
    except ValidationError as error:
        task_id, correlation_id = get_message_ids(message)
        return StructuringAgentResponse(
            task_id=task_id,
            correlation_id=correlation_id,
            status="failed",
            errors=[AgentError(
                code="INVALID_AGENT_REQUEST",
                message="The A2A message does not match the structuring request contract.",
                details={"validation_errors": error.errors(include_input=False)},
            )],
        )
    return await process_structuring_request(request, structurer=structurer)


def get_message_ids(message: str) -> tuple[str, str]:
    import json
    try:
        data: Any = json.loads(message)
    except (TypeError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    task_id = data.get("task_id")
    correlation_id = data.get("correlation_id")
    if not isinstance(task_id, str) or not task_id.strip():
        task_id = generate_id()
    if not isinstance(correlation_id, str) or not correlation_id.strip():
        correlation_id = generate_id()
    return task_id, correlation_id
