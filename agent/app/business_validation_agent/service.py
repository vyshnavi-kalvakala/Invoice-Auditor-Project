"""Typed business-validation service."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import ValidationError

from app.contracts.a2a import AgentRequest, AgentResponse, generate_id
from app.contracts.business_validation import BusinessValidationRequest, BusinessValidationResult
from app.contracts.errors import AgentError


BusinessValidationAgentRequest = AgentRequest[BusinessValidationRequest]
BusinessValidationAgentResponse = AgentResponse[BusinessValidationResult]
Validator = Callable[[BusinessValidationRequest], Awaitable[BusinessValidationResult]]


async def validate_with_existing_pipeline(
    request: BusinessValidationRequest,
) -> BusinessValidationResult:
    from app.business_validation_agent.mcp_client import validate_invoice_via_mcp

    return await validate_invoice_via_mcp(request)


async def process_business_validation_request(
    request: BusinessValidationAgentRequest,
    *,
    validator: Validator = validate_with_existing_pipeline,
) -> BusinessValidationAgentResponse:
    try:
        result = await validator(request.payload)
    except (asyncio.TimeoutError, TimeoutError):
        return failed_response(request, "VALIDATION_TIMEOUT", "Business validation timed out.", True)
    except (ConnectionError, OSError):
        return failed_response(request, "ERP_UNAVAILABLE", "The ERP validation service is unavailable.", True)
    except ValidationError:
        return failed_response(request, "INVALID_VALIDATION_RESULT", "The validation result did not match its contract.", True)
    except Exception:
        return failed_response(request, "BUSINESS_VALIDATION_FAILED", "Business validation failed.", True)
    return BusinessValidationAgentResponse(
        task_id=request.task_id,
        correlation_id=request.correlation_id,
        status="completed",
        result=result,
    )


def failed_response(request, code: str, message: str, retryable: bool):
    return BusinessValidationAgentResponse(
        task_id=request.task_id,
        correlation_id=request.correlation_id,
        status="failed",
        errors=[AgentError(code=code, message=message, retryable=retryable)],
    )


async def process_a2a_message(
    message: str,
    *,
    validator: Validator = validate_with_existing_pipeline,
) -> BusinessValidationAgentResponse:
    try:
        request = BusinessValidationAgentRequest.model_validate_json(message)
    except ValidationError as error:
        task_id, correlation_id = get_message_ids(message)
        return BusinessValidationAgentResponse(
            task_id=task_id,
            correlation_id=correlation_id,
            status="failed",
            errors=[AgentError(
                code="INVALID_AGENT_REQUEST",
                message="The A2A message does not match the business-validation request contract.",
                details={"validation_errors": error.errors(include_input=False)},
            )],
        )
    return await process_business_validation_request(request, validator=validator)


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
