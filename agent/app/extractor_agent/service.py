"""Typed extraction service shared by HTTP and A2A transports."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import ValidationError

from app.contracts.a2a import AgentRequest, AgentResponse, generate_id
from app.contracts.errors import AgentError
from app.contracts.extraction import ExtractionRequest, ExtractionResult
from app.extractor_agent.mcp_client import harvest_invoice_via_mcp


logger = logging.getLogger(__name__)

ExtractionAgentRequest = AgentRequest[ExtractionRequest]
ExtractionAgentResponse = AgentResponse[ExtractionResult]
Harvester = Callable[[ExtractionRequest], Awaitable[ExtractionResult]]


async def process_extraction_request(
    request: ExtractionAgentRequest,
    *,
    harvester: Harvester = harvest_invoice_via_mcp,
) -> ExtractionAgentResponse:
    """Run the MCP data harvester and preserve A2A task identity."""
    try:
        result = await harvester(request.payload)
    except asyncio.TimeoutError:
        logger.warning("Extractor MCP request timed out", exc_info=True)
        return failed_response(
            request,
            code="MCP_TIMEOUT",
            message="The data harvester timed out.",
            retryable=True,
        )
    except (ConnectionError, OSError):
        logger.warning("Extractor MCP service is unavailable", exc_info=True)
        return failed_response(
            request,
            code="MCP_UNAVAILABLE",
            message="The data harvester is unavailable.",
            retryable=True,
        )
    except ValueError as error:
        logger.info("Extractor rejected the invoice: %s", error)
        return failed_response(
            request,
            code="INVALID_INVOICE_FILE",
            message=str(error),
            retryable=False,
        )
    except Exception:
        logger.exception("Extractor MCP invocation failed")
        return failed_response(
            request,
            code="EXTRACTION_FAILED",
            message="Invoice extraction failed.",
            retryable=True,
        )

    return ExtractionAgentResponse(
        task_id=request.task_id,
        correlation_id=request.correlation_id,
        status="completed",
        result=result,
    )


def failed_response(
    request: ExtractionAgentRequest,
    *,
    code: str,
    message: str,
    retryable: bool,
) -> ExtractionAgentResponse:
    """Build a contract-valid terminal failure response."""
    return ExtractionAgentResponse(
        task_id=request.task_id,
        correlation_id=request.correlation_id,
        status="failed",
        errors=[
            AgentError(
                code=code,
                message=message,
                retryable=retryable,
            )
        ],
    )


async def process_a2a_message(
    message: str,
    *,
    harvester: Harvester = harvest_invoice_via_mcp,
) -> ExtractionAgentResponse:
    """Validate a JSON A2A message and return a JSON-ready response contract."""
    try:
        request = ExtractionAgentRequest.model_validate_json(message)
    except ValidationError as error:
        task_id, correlation_id = get_message_ids(message)
        return ExtractionAgentResponse(
            task_id=task_id,
            correlation_id=correlation_id,
            status="failed",
            errors=[
                AgentError(
                    code="INVALID_AGENT_REQUEST",
                    message="The A2A message does not match the extraction request contract.",
                    retryable=False,
                    details={"validation_errors": error.errors(include_input=False)},
                )
            ],
        )

    return await process_extraction_request(request, harvester=harvester)


def get_message_ids(message: str) -> tuple[str, str]:
    """Recover valid task identifiers from malformed input when possible."""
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
