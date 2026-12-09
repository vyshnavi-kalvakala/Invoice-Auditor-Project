"""Google ADK A2A adapter for the deterministic Human Audit workflow."""

import os

from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.agents import LlmAgent

from app.agent_model import AGENT_GENERATION_CONFIG, build_agent_model
from app.humanaudit.agent_service import process_human_audit_message


async def run_human_audit(request_json: str) -> str:
    """Record feedback and optionally revalidate, report, persist, and reindex."""
    response = await process_human_audit_message(request_json)
    return response.model_dump_json()


root_agent = LlmAgent(
    model=build_agent_model("human-audit-agent"),
    name="human_audit_agent",
    description="Coordinates human invoice feedback and optional revalidation.",
    instruction="""
You are the Human Audit Agent. Receive exactly one JSON AgentRequest.
Call run_human_audit exactly once with the unmodified request JSON.
The tool records feedback, then checks revalidate before applying or validating
corrections. When requested, it delegates to Business Validation and Reporting
over A2A, saves the reviewed invoice, and refreshes the search index.
Never validate, change corrections, generate reports, or retry the workflow yourself.
Return only the exact JSON returned by the tool, including warnings and failures.
""".strip(),
    tools=[run_human_audit],
    generate_content_config=AGENT_GENERATION_CONFIG,
)

human_audit_a2a_app = to_a2a(
    root_agent,
    host=os.getenv("A2A_ADVERTISED_HOST", "agent"),
    port=int(os.getenv("A2A_ADVERTISED_PORT", "8000")),
    protocol=os.getenv("A2A_ADVERTISED_PROTOCOL", "http"),
    rpc_path="a2a/human-audit",
)