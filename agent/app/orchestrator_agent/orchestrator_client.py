"""Folder-monitor client for the ADK Main Orchestrator Agent."""

import os

from app.contracts.a2a import AgentRequest
from app.contracts.orchestration import OrchestrationRequest
from app.orchestrator_agent.agent_service import (
    OrchestrationAgentResponse,
    full_responses,
)
from app.orchestrator_agent.specialist_client import send_specialist_request


class OrchestratorA2AClient:
    def __init__(self):
        self.endpoint = os.getenv(
            "A2A_ORCHESTRATOR_URL",
            "http://127.0.0.1:8000/a2a/orchestrator",
        )

    def invoke(self, state):
        request = AgentRequest[OrchestrationRequest](
            thread_id=str(state.get("thread_id") or state["file_checksum"]),
            requesting_agent="invoice_monitor",
            payload=OrchestrationRequest(
                file_path=state["file_path"],
                file_checksum=state["file_checksum"],
                metadata_path=state.get("metadata_path"),
            ),
        )
        response = send_specialist_request(
            request,
            endpoint=self.endpoint,
            response_type=OrchestrationAgentResponse,
            agent_name="Main Orchestrator Agent",
            # Coordination includes multiple specialist and model calls.
            timeout=float(os.getenv("A2A_ORCHESTRATOR_TIMEOUT_SECONDS", "600")),
            attempts=1,
            retry_delay=float(os.getenv("A2A_RETRY_SECONDS", "1")),
        )
        if response.status != "completed" or response.result is None:
            codes = ", ".join(error.code for error in response.errors)
            raise RuntimeError(
                f"Main Orchestrator Agent failed: {codes or response.status}"
            )
        full = full_responses.pop(response.task_id, None)
        if full is None or full.result is None:
            raise RuntimeError("Main Orchestrator did not produce a policy-verified workflow result")
        return full.result.state


def build_orchestrator_a2a_client() -> OrchestratorA2AClient:
    return OrchestratorA2AClient()


def orchestrator_endpoint() -> str:
    return os.getenv("A2A_ORCHESTRATOR_URL", "http://127.0.0.1:8000/a2a/orchestrator")


def orchestrator_timeout() -> float:
    return float(os.getenv("A2A_ORCHESTRATOR_TIMEOUT_SECONDS", "600"))


def build_rag_client_via_orchestrator():
    """RAG queries from the API reach the RAG Agent only through the orchestrator."""
    from app.rag_agent.a2a_client import RagA2AClient

    return RagA2AClient(endpoint=orchestrator_endpoint(), timeout=orchestrator_timeout(), attempts=1)


def build_human_audit_client_via_orchestrator():
    """Human corrections from the API reach the Human Audit Agent only through the orchestrator."""
    from app.humanaudit.a2a_client import HumanAuditA2AClient

    return HumanAuditA2AClient(endpoint=orchestrator_endpoint(), timeout=orchestrator_timeout())
