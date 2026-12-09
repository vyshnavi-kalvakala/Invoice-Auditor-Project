"""Typed translation service shared by HTTP and A2A transports."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import ValidationError

from app.contracts.a2a import AgentRequest, AgentResponse, generate_id
from app.contracts.errors import AgentError
from app.contracts.translation import TranslationRequest, TranslationResult


logger = logging.getLogger(__name__)

TranslationAgentRequest = AgentRequest[TranslationRequest]
TranslationAgentResponse = AgentResponse[TranslationResult]
Translator = Callable[[TranslationRequest], Awaitable[TranslationResult]]


async def translate_with_existing_pipeline(
    request: TranslationRequest,
) -> TranslationResult:
    """Translate through the Translator Agent's MCP tool server."""
    from app.translator_agent.mcp_client import translate_invoice_via_mcp

    return await translate_invoice_via_mcp(request)


async def process_translation_request(
    request: TranslationAgentRequest,
    *,
    translator: Translator = translate_with_existing_pipeline,
) -> TranslationAgentResponse:
    """Translate invoice text while preserving A2A task identity."""
    try:
        result = await translator(request.payload)
    except (asyncio.TimeoutError, TimeoutError):
        logger.warning("Translation request timed out", exc_info=True)
        return failed_response(
            request,
            code="TRANSLATION_TIMEOUT",
            message="Invoice translation timed out.",
            retryable=True,
        )
    except (ConnectionError, OSError):
        logger.warning("Translation service is unavailable", exc_info=True)
        return failed_response(
            request,
            code="TRANSLATION_UNAVAILABLE",
            message="The translation service is unavailable.",
            retryable=True,
        )
    except ValidationError:
        logger.warning("Translator returned an invalid result", exc_info=True)
        return failed_response(
            request,
            code="INVALID_TRANSLATION_RESULT",
            message="The translation result did not match its contract.",
            retryable=True,
        )
    except ValueError:
        logger.warning("Translation model returned invalid content", exc_info=True)
        return failed_response(
            request,
            code="TRANSLATION_FAILED",
            message="Invoice translation failed.",
            retryable=True,
        )
    except Exception:
        logger.exception("Invoice translation failed")
        return failed_response(
            request,
            code="TRANSLATION_FAILED",
            message="Invoice translation failed.",
            retryable=True,
        )

    return TranslationAgentResponse(
        task_id=request.task_id,
        correlation_id=request.correlation_id,
        status="completed",
        result=result,
    )


def failed_response(
    request: TranslationAgentRequest,
    *,
    code: str,
    message: str,
    retryable: bool,
) -> TranslationAgentResponse:
    return TranslationAgentResponse(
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
    translator: Translator = translate_with_existing_pipeline,
) -> TranslationAgentResponse:
    """Validate a JSON A2A message and return a typed response."""
    try:
        request = TranslationAgentRequest.model_validate_json(message)
    except ValidationError as error:
        task_id, correlation_id = get_message_ids(message)
        return TranslationAgentResponse(
            task_id=task_id,
            correlation_id=correlation_id,
            status="failed",
            errors=[
                AgentError(
                    code="INVALID_AGENT_REQUEST",
                    message=(
                        "The A2A message does not match the translation "
                        "request contract."
                    ),
                    retryable=False,
                    details={
                        "validation_errors": error.errors(include_input=False)
                    },
                )
            ],
        )

    return await process_translation_request(request, translator=translator)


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
