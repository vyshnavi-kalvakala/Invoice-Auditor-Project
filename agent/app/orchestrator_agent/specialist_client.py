"""Shared A2A transport used by deterministic specialist clients."""

import logging
import time
from typing import Any

import httpx

from app.orchestrator_agent.a2a_client import A2AClientError, collect_text_parts, settle_task
from app.security.internal_auth import auth_headers

logger = logging.getLogger(__name__)


def send_specialist_request(
    request,
    *,
    endpoint: str,
    response_type,
    agent_name: str,
    timeout: float,
    attempts: int,
    retry_delay: float,
):
    if attempts < 1:
        raise ValueError("A2A_MAX_ATTEMPTS must be at least 1")
    envelope = {
        "jsonrpc": "2.0",
        "id": request.task_id,
        "method": "message/send",
        "params": {
            "message": {
                "role": "user",
                "parts": [{"kind": "text", "text": request.model_dump_json()}],
                "messageId": request.task_id,
                "contextId": request.thread_id,
            }
        },
    }
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            with httpx.Client(timeout=timeout, headers=auth_headers()) as client:
                response = client.post(endpoint, json=envelope)
                response.raise_for_status()
                envelope_json = settle_task(
                    client, endpoint, response.json(), wait_seconds=timeout,
                )
            return parse_specialist_response(
                envelope_json,
                request=request,
                response_type=response_type,
                agent_name=agent_name,
            )
        except (httpx.HTTPError, ValueError, A2AClientError) as error:
            last_error = error
            if attempt < attempts:
                time.sleep(retry_delay)
    raise A2AClientError(
        f"{agent_name} did not return a valid response after {attempts} attempt(s)."
    ) from last_error


def parse_specialist_response(
    envelope: Any,
    *,
    request,
    response_type,
    agent_name: str,
):
    if not isinstance(envelope, dict):
        raise A2AClientError("A2A response must be a JSON object.")
    if envelope.get("error") is not None:
        raise A2AClientError(f"{agent_name} returned a JSON-RPC error.")
    for text in reversed(collect_text_parts(envelope.get("result"))):
        # The LLM may wrap the JSON in code fences or add prose around it.
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            continue
        try:
            response = response_type.model_validate_json(text[start : end + 1])
        except (ValueError, TypeError) as error:
            logger.warning(
                "%s output failed contract validation (%d chars, tail=%r): %s",
                agent_name, len(text), text[-200:], str(error)[:500],
            )
            continue
        if (
            response.task_id != request.task_id
            or response.correlation_id != request.correlation_id
        ):
            raise A2AClientError(f"{agent_name} response identity mismatch.")
        return response
    raise A2AClientError(f"A2A result contained no {agent_name} response contract.")
