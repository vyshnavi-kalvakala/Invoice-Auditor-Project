"""A2A JSON-RPC client for the Extractor Agent."""

import json
import os
import time
from typing import Any

import httpx

from app.security.internal_auth import auth_headers
from app.extractor_agent.service import (
    ExtractionAgentRequest,
    ExtractionAgentResponse,
)


class A2AClientError(RuntimeError):
    """Raised when the remote agent cannot return a valid response."""


class A2ATaskInterrupted(RuntimeError):
    """Base for task outcomes that must not be retried by resubmitting the request."""


class A2AInputRequired(A2ATaskInterrupted):
    """The remote task needs input or authorization before it can continue."""


class A2ATaskPending(A2ATaskInterrupted):
    """The remote task is still running after the bounded wait."""


def settle_task(client, endpoint, envelope, *, wait_seconds, interval=1.0):
    """Follow a submitted/working task with tasks/get instead of resubmitting it."""
    deadline = time.monotonic() + wait_seconds
    while True:
        result = envelope.get("result") if isinstance(envelope, dict) else None
        status = result.get("status") if isinstance(result, dict) else None
        state = status.get("state") if isinstance(status, dict) else None
        if state in {"input-required", "auth-required"}:
            raise A2AInputRequired(state)
        if state not in {"submitted", "working"}:
            return envelope
        if not isinstance(result.get("id"), str):
            raise A2AClientError("A2A task has no identifier.")
        if time.monotonic() >= deadline:
            raise A2ATaskPending(result["id"])
        time.sleep(interval)
        response = client.post(endpoint, json={
            "jsonrpc": "2.0", "id": result["id"], "method": "tasks/get",
            "params": {"id": result["id"]},
        })
        response.raise_for_status()
        envelope = response.json()


class ExtractorA2AClient:
    def __init__(
        self,
        endpoint: str | None = None,
        timeout: float | None = None,
        attempts: int | None = None,
        retry_delay: float | None = None,
    ):
        self.endpoint = endpoint or os.getenv(
            "A2A_EXTRACTOR_URL",
            "http://127.0.0.1:8000/a2a/extractor",
        )
        self.timeout = timeout or float(os.getenv("A2A_TIMEOUT_SECONDS", "60"))
        self.attempts = attempts or int(os.getenv("A2A_MAX_ATTEMPTS", "3"))
        self.retry_delay = (
            retry_delay
            if retry_delay is not None
            else float(os.getenv("A2A_RETRY_SECONDS", "1"))
        )

        if self.attempts < 1:
            raise ValueError("A2A_MAX_ATTEMPTS must be at least 1")

    def extract(
        self,
        request: ExtractionAgentRequest,
    ) -> ExtractionAgentResponse:
        """Send one extraction request using the standard A2A message method."""
        rpc_request = {
            "jsonrpc": "2.0",
            "id": request.task_id,
            "method": "message/send",
            "params": {
                "message": {
                    "role": "user",
                    "parts": [
                        {
                            "kind": "text",
                            "text": request.model_dump_json(),
                        }
                    ],
                    "messageId": request.task_id,
                    "contextId": request.thread_id,
                }
            },
        }

        last_error: Exception | None = None
        for attempt in range(1, self.attempts + 1):
            try:
                with httpx.Client(timeout=self.timeout, headers=auth_headers()) as client:
                    response = client.post(self.endpoint, json=rpc_request)
                    response.raise_for_status()
                    envelope = settle_task(
                        client, self.endpoint, response.json(), wait_seconds=self.timeout,
                    )
                return parse_extraction_response(
                    envelope,
                    expected=request,
                )
            except (httpx.HTTPError, ValueError, A2AClientError) as error:
                last_error = error
                if attempt < self.attempts:
                    time.sleep(self.retry_delay)

        raise A2AClientError(
            f"Extractor Agent did not return a valid response after "
            f"{self.attempts} attempt(s)."
        ) from last_error


def parse_extraction_response(
    envelope: Any,
    *,
    expected: ExtractionAgentRequest,
) -> ExtractionAgentResponse:
    """Find and validate the contract JSON in an A2A task or message result."""
    if not isinstance(envelope, dict):
        raise A2AClientError("A2A response must be a JSON object.")

    if envelope.get("error") is not None:
        raise A2AClientError("Extractor Agent returned a JSON-RPC error.")

    texts = collect_text_parts(envelope.get("result"))
    for text in reversed(texts):
        # The LLM may wrap the JSON in code fences or add prose around it.
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            continue
        try:
            response = ExtractionAgentResponse.model_validate_json(
                text[start : end + 1]
            )
        except (ValueError, TypeError):
            continue

        if (
            response.task_id != expected.task_id
            or response.correlation_id != expected.correlation_id
        ):
            raise A2AClientError("Extractor Agent response identity mismatch.")
        return response

    raise A2AClientError("A2A result contained no extraction response contract.")


def collect_text_parts(value: Any) -> list[str]:
    """Collect text fields from A2A messages, artifacts, and task history."""
    texts: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "text" and isinstance(item, str):
                texts.append(item)
            else:
                texts.extend(collect_text_parts(item))
    elif isinstance(value, list):
        for item in value:
            texts.extend(collect_text_parts(item))
    return texts
