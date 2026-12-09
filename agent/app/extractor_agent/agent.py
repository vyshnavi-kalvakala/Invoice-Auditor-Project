"""Google ADK adapter and standard A2A application for extraction."""

import os

from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.agents import LlmAgent

from app.agent_model import AGENT_GENERATION_CONFIG, build_agent_model
from app.extractor_agent.service import process_a2a_message


async def extract_invoice(request_json: str) -> str:
    """Extract invoice text through the validated MCP data_harvester flow."""
    response = await process_a2a_message(request_json)
    return response.model_dump_json()


root_agent = LlmAgent(
    model=build_agent_model("extractor-agent"),
    name="extractor_agent",
    description=(
        "Extracts text from PDF, DOCX, and PNG invoices by invoking the "
        "data_harvester MCP tool. Input and output are JSON contracts."
    ),
    instruction="""
You are the Invoice Extraction Agent.
You receive exactly one JSON AgentRequest for invoice extraction.
Always call extract_invoice with the complete request JSON.
Never extract, summarize, or invent invoice content yourself.
After the tool returns, output only the exact JSON returned by the tool.
""".strip(),
    tools=[extract_invoice],
    generate_content_config=AGENT_GENERATION_CONFIG,
)

extractor_a2a_app = to_a2a(
    root_agent,
    host=os.getenv("A2A_ADVERTISED_HOST", "agent"),
    port=int(os.getenv("A2A_ADVERTISED_PORT", "8000")),
    protocol=os.getenv("A2A_ADVERTISED_PROTOCOL", "http"),
    rpc_path="a2a/extractor",
)
