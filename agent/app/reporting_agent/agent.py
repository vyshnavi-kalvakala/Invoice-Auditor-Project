"""Google ADK adapter for JSON/HTML report generation."""

import os

from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.agents import LlmAgent

from app.agent_model import AGENT_GENERATION_CONFIG, build_agent_model
from app.reporting_agent.service import process_a2a_message


async def generate_report(request_json: str) -> str:
    """Generate the validated JSON and HTML invoice audit reports."""
    response = await process_a2a_message(request_json)
    return response.model_dump_json()


root_agent = LlmAgent(
    model=build_agent_model("reporting-agent"),
    name="reporting_agent",
    description="Generates the existing JSON and HTML invoice audit reports.",
    instruction="""
You are the Invoice Reporting Agent.
You receive exactly one JSON AgentRequest containing invoice and validation data.
Always call generate_report with the complete request JSON.
Generate only the supported JSON and HTML reports through the tool.
Never alter the validation status, recommendation, or discrepancies.
After the tool returns, output only the exact JSON returned by the tool.
""".strip(),
    tools=[generate_report],
    generate_content_config=AGENT_GENERATION_CONFIG,
)

reporting_a2a_app = to_a2a(
    root_agent,
    host=os.getenv("A2A_ADVERTISED_HOST", "agent"),
    port=int(os.getenv("A2A_ADVERTISED_PORT", "8000")),
    protocol=os.getenv("A2A_ADVERTISED_PROTOCOL", "http"),
    rpc_path="a2a/reporter",
)
