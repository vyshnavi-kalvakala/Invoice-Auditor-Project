"""Google ADK adapter and standard A2A application for translation."""

import os

from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.agents import LlmAgent

from app.agent_model import AGENT_GENERATION_CONFIG, build_agent_model
from app.translator_agent.service import process_a2a_message


async def translate_invoice(request_json: str) -> str:
    """Detect language and translate through the validated translation flow."""
    response = await process_a2a_message(request_json)
    return response.model_dump_json()


root_agent = LlmAgent(
    model=build_agent_model("translator-agent"),
    name="translator_agent",
    description=(
        "Detects invoice language and translates non-English invoice text "
        "to English while preserving financial identifiers and values."
    ),
    instruction="""
You are the Invoice Translation Agent.
You receive exactly one JSON AgentRequest containing extracted invoice text.
Always call translate_invoice with the complete request JSON.
Do not change identifiers, amounts, dates, currency codes, or line boundaries.
Never translate independently of the tool.
After the tool returns, output only the exact JSON returned by the tool.
""".strip(),
    tools=[translate_invoice],
    generate_content_config=AGENT_GENERATION_CONFIG,
)

translator_a2a_app = to_a2a(
    root_agent,
    host=os.getenv("A2A_ADVERTISED_HOST", "agent"),
    port=int(os.getenv("A2A_ADVERTISED_PORT", "8000")),
    protocol=os.getenv("A2A_ADVERTISED_PROTOCOL", "http"),
    rpc_path="a2a/translator",
)
