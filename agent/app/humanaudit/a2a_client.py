"""API client for the Human Audit A2A agent."""

import os
from uuid import uuid4

from app.contracts.a2a import AgentRequest
from app.contracts.human_audit import HumanAuditRequest
from app.humanaudit.agent_service import HumanAuditAgentResponse
from app.orchestrator_agent.specialist_client import send_specialist_request


class HumanAuditA2AClient:
    def __init__(self, endpoint=None, timeout=None):
        self.endpoint = endpoint or os.getenv(
            "A2A_HUMAN_AUDIT_URL", "http://127.0.0.1:8000/a2a/human-audit",
        )
        self.timeout = timeout or float(os.getenv("A2A_HUMAN_AUDIT_TIMEOUT_SECONDS", "600"))

    def send(self, request: AgentRequest[HumanAuditRequest]) -> HumanAuditAgentResponse:
        # Feedback writes are not idempotent, so never resubmit automatically.
        return send_specialist_request(
            request,
            endpoint=self.endpoint,
            response_type=HumanAuditAgentResponse,
            agent_name="Human Audit Agent",
            timeout=self.timeout,
            attempts=1,
            retry_delay=0,
        )

    def review(self, payload: HumanAuditRequest):
        request = AgentRequest[HumanAuditRequest](
            thread_id=f"human-review-{uuid4()}",
            invoice_id=payload.invoice_id,
            requesting_agent="human_review_api",
            payload=payload,
        )
        response = self.send(request)
        if response.status != "completed" or response.result is None:
            codes = ", ".join(error.code for error in response.errors)
            raise RuntimeError(f"Human Audit Agent failed: {codes or response.status}")
        return response.result