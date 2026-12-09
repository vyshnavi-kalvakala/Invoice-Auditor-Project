"""Typed JSON/HTML reporting service."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import ValidationError

from app.contracts.a2a import AgentRequest, AgentResponse, generate_id
from app.contracts.errors import AgentError
from app.contracts.reporting import ReportingRequest, ReportingResult


ReportingAgentRequest = AgentRequest[ReportingRequest]
ReportingAgentResponse = AgentResponse[ReportingResult]
Reporter = Callable[[ReportingRequest], Awaitable[ReportingResult]]


async def report_with_existing_pipeline(
    request: ReportingRequest,
) -> ReportingResult:
    from app.reporting_agent.mcp_client import generate_report_via_mcp

    return await generate_report_via_mcp(request)


async def process_reporting_request(
    request: ReportingAgentRequest,
    *,
    reporter: Reporter = report_with_existing_pipeline,
) -> ReportingAgentResponse:
    try:
        result = await reporter(request.payload)
    except (asyncio.TimeoutError, TimeoutError):
        return failed_response(request, "REPORTING_TIMEOUT", "Report generation timed out.", True)
    except (OSError, PermissionError):
        return failed_response(request, "REPORT_STORAGE_UNAVAILABLE", "The report output location is unavailable.", True)
    except ValidationError:
        return failed_response(request, "INVALID_REPORTING_RESULT", "The reporting result did not match its contract.", True)
    except Exception:
        return failed_response(request, "REPORTING_FAILED", "Report generation failed.", True)
    return ReportingAgentResponse(
        task_id=request.task_id,
        correlation_id=request.correlation_id,
        status="completed",
        result=result,
    )


def failed_response(request, code: str, message: str, retryable: bool):
    return ReportingAgentResponse(
        task_id=request.task_id,
        correlation_id=request.correlation_id,
        status="failed",
        errors=[AgentError(code=code, message=message, retryable=retryable)],
    )


async def process_a2a_message(
    message: str,
    *,
    reporter: Reporter = report_with_existing_pipeline,
) -> ReportingAgentResponse:
    try:
        request = ReportingAgentRequest.model_validate_json(message)
    except ValidationError as error:
        task_id, correlation_id = get_message_ids(message)
        return ReportingAgentResponse(
            task_id=task_id,
            correlation_id=correlation_id,
            status="failed",
            errors=[AgentError(
                code="INVALID_AGENT_REQUEST",
                message="The A2A message does not match the reporting request contract.",
                details={"validation_errors": error.errors(include_input=False)},
            )],
        )
    return await process_reporting_request(request, reporter=reporter)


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
