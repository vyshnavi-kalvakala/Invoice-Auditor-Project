"""Client for the RAG A2A agent."""

import os
from uuid import uuid4

from app.contracts.rag import RagAgentRequest, RagAgentResponse, RagQueryRequest, RagQueryResult
from app.orchestrator_agent.specialist_client import send_specialist_request


class GuardrailBlocked(RuntimeError):
    """The RAG agent refused the question under its input guardrails."""

    def __init__(self, reasons: list[str]):
        super().__init__("Blocked by guardrails: " + ", ".join(reasons))
        self.reasons = reasons


class RagA2AClient:
    def __init__(self, endpoint=None, timeout=None, attempts=None, retry_delay=None):
        self.endpoint = endpoint or os.getenv("A2A_RAG_URL", "http://127.0.0.1:8000/a2a/rag")
        self.timeout = timeout or float(os.getenv("A2A_RAG_TIMEOUT_SECONDS", "180"))
        self.attempts = attempts or int(os.getenv("A2A_RAG_MAX_ATTEMPTS", "2"))
        self.retry_delay = retry_delay if retry_delay is not None else float(os.getenv("A2A_RETRY_SECONDS", "1"))

    def send(self, request: RagAgentRequest) -> RagAgentResponse:
        return send_specialist_request(
            request,
            endpoint=self.endpoint,
            response_type=RagAgentResponse,
            agent_name="RAG Agent",
            timeout=self.timeout,
            attempts=self.attempts,
            retry_delay=self.retry_delay,
        )

    def query(self, payload: RagQueryRequest, requesting_agent: str = "query_api") -> RagQueryResult:
        response = self.send(RagAgentRequest(
            thread_id=f"rag-query-{uuid4()}",
            invoice_id=payload.invoice_id,
            requesting_agent=requesting_agent,
            payload=payload,
        ))
        if response.status != "completed" or response.result is None:
            for error in response.errors:
                if error.code == "GUARDRAIL_BLOCKED":
                    raise GuardrailBlocked(error.details.get("reasons", []))
            codes = ", ".join(error.code for error in response.errors)
            raise RuntimeError(f"RAG Agent failed: {codes or response.status}")
        return response.result
