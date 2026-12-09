"""A2A JSON-RPC client for the Translator Agent."""

import os
import time
from typing import Any

import httpx

from app.orchestrator_agent.a2a_client import A2AClientError, collect_text_parts, settle_task
from app.security.internal_auth import auth_headers
from app.translator_agent.service import (
    TranslationAgentRequest,
    TranslationAgentResponse,
)


class TranslatorA2AClient:
    def __init__(
        self,
        endpoint: str | None = None,
        timeout: float | None = None,
        attempts: int | None = None,
        retry_delay: float | None = None,
    ):
        self.endpoint = endpoint or os.getenv(
            "A2A_TRANSLATOR_URL",
            "http://127.0.0.1:8000/a2a/translator",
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

    def translate(
        self,
        request: TranslationAgentRequest,
    ) -> TranslationAgentResponse:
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
                return parse_translation_response(
                    envelope,
                    expected=request,
                )
            except (httpx.HTTPError, ValueError, A2AClientError) as error:
                last_error = error
                if attempt < self.attempts:
                    time.sleep(self.retry_delay)

        raise A2AClientError(
            "Translator Agent did not return a valid response after "
            f"{self.attempts} attempt(s)."
        ) from last_error


def parse_translation_response(
    envelope: Any,
    *,
    expected: TranslationAgentRequest,
) -> TranslationAgentResponse:
    if not isinstance(envelope, dict):
        raise A2AClientError("A2A response must be a JSON object.")
    if envelope.get("error") is not None:
        raise A2AClientError("Translator Agent returned a JSON-RPC error.")

    for text in reversed(collect_text_parts(envelope.get("result"))):
        # The LLM may wrap the JSON in code fences or add prose around it.
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            continue
        try:
            response = TranslationAgentResponse.model_validate_json(
                text[start : end + 1]
            )
        except (ValueError, TypeError):
            continue
        if (
            response.task_id != expected.task_id
            or response.correlation_id != expected.correlation_id
        ):
            raise A2AClientError("Translator Agent response identity mismatch.")
        return response

    raise A2AClientError("A2A result contained no translation response contract.")
