"""Google ADK A2A adapter for the LangGraph RAG pipeline."""

import os

from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.agents import LlmAgent
from google.adk.models.llm_response import LlmResponse
from google.adk.tools.tool_context import ToolContext
from google.genai import types

from app.agent_model import (
    AGENT_GENERATION_CONFIG,
    TOOL_RESULT_STATE_KEY,
    build_agent_model,
    relay_tool_result,
    reuse_tool_result,
)
from app.rag_agent.service import process_rag_message


async def answer_invoice_query(request_json: str, tool_context: ToolContext) -> str:
    """Answer a question about processed invoices with the RAG pipeline."""
    response = await process_rag_message(request_json)
    result = response.model_dump_json()
    tool_context.state[TOOL_RESULT_STATE_KEY] = result
    return result


def force_rag_tool_call(callback_context, llm_request):
    """Call the tool directly so the model never echoes or refuses the request."""
    if callback_context.state.get(TOOL_RESULT_STATE_KEY):
        return reuse_tool_result(callback_context, llm_request)
    contents = llm_request.contents or []
    if not contents or contents[-1].role != "user":
        return None
    parts = contents[-1].parts or []
    if any(part.function_response for part in parts):
        return None
    text = "".join(part.text or "" for part in parts)
    if not text:
        return None
    return LlmResponse(content=types.Content(role="model", parts=[
        types.Part(function_call=types.FunctionCall(name="answer_invoice_query", args={"request_json": text})),
    ]))


root_agent = LlmAgent(
    model=build_agent_model("rag-agent"),
    name="rag_agent",
    description=(
        "Answers questions about processed invoices and their audit reports using "
        "indexing, retrieval, re-ranking, generation and RAG-triad reflection."
    ),
    instruction="""
You are the Invoice RAG Agent. You receive exactly one JSON AgentRequest containing a question.
Always call answer_invoice_query exactly once with the complete, unmodified request JSON.
Never answer, retrieve, rank, evaluate, or retry yourself.
After the tool returns, output only the exact JSON returned by the tool.
""".strip(),
    tools=[answer_invoice_query],
    before_model_callback=force_rag_tool_call,
    after_model_callback=relay_tool_result,
    generate_content_config=AGENT_GENERATION_CONFIG,
)

rag_a2a_app = to_a2a(
    root_agent,
    host=os.getenv("A2A_ADVERTISED_HOST", "agent"),
    port=int(os.getenv("A2A_ADVERTISED_PORT", "8000")),
    protocol=os.getenv("A2A_ADVERTISED_PROTOCOL", "http"),
    rpc_path="a2a/rag",
)
