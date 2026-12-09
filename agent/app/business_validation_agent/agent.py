"""Google ADK adapter for deterministic business validation."""

import os

from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.agents import LlmAgent
from google.adk.tools.tool_context import ToolContext

from app.agent_model import (
    AGENT_GENERATION_CONFIG,
    TOOL_RESULT_STATE_KEY,
    build_agent_model,
    relay_tool_result,
    reuse_tool_result,
)
from app.business_validation_agent.service import process_a2a_message


async def validate_invoice(request_json: str, tool_context: ToolContext) -> str:
    """Validate structured invoice data against ERP rules and tolerances."""
    response = await process_a2a_message(request_json)
    result = response.model_dump_json(by_alias=True)
    tool_context.state[TOOL_RESULT_STATE_KEY] = result
    return result


root_agent = LlmAgent(
    model=build_agent_model("validation-agent"),
    name="business_validation_agent",
    description="Validates structured invoice fields against ERP records and configured tolerances.",
    instruction="""
You are the Invoice Business Validation Agent.
You receive exactly one JSON AgentRequest containing a structured invoice.
Always call validate_invoice with the complete request JSON.
Use only the tool result for ERP comparisons, tolerances, discrepancies, and recommendations.
Never approve, reject, calculate, or invent validation results yourself.
After the tool returns, output only the exact JSON returned by the tool.
""".strip(),
    tools=[validate_invoice],
    before_model_callback=reuse_tool_result,
    after_model_callback=relay_tool_result,
    generate_content_config=AGENT_GENERATION_CONFIG,
)

business_validation_a2a_app = to_a2a(
    root_agent,
    host=os.getenv("A2A_ADVERTISED_HOST", "agent"),
    port=int(os.getenv("A2A_ADVERTISED_PORT", "8000")),
    protocol=os.getenv("A2A_ADVERTISED_PROTOCOL", "http"),
    rpc_path="a2a/validator",
)
