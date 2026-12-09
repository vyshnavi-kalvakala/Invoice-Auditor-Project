"""Shared model configuration for Google ADK LLM agents."""

import os

from google.adk.models.lite_llm import LiteLlm
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from app.observability import llm_metadata


def build_agent_model(agent_name: str = "adk-agent") -> LiteLlm:
    return LiteLlm(
        model=os.getenv(
            "ADK_AGENT_MODEL",
            "bedrock/us.anthropic.claude-haiku-4-5-20251001-v1:0",
        ),
        metadata=llm_metadata(agent_name, "decide"),
    )


AGENT_GENERATION_CONFIG = types.GenerateContentConfig(temperature=0, max_output_tokens=8192)

TOOL_RESULT_STATE_KEY = "temp:tool_result_json"


def reuse_tool_result(callback_context, llm_request):
    """After the tool has run, answer with its stored JSON instead of paying for another model call."""
    stored = callback_context.state.get(TOOL_RESULT_STATE_KEY)
    if not stored:
        return None
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(text=stored)]))


def relay_tool_result(callback_context, llm_response):
    """Replace the model's final text with the stored tool JSON so it is never paraphrased."""
    stored = callback_context.state.get(TOOL_RESULT_STATE_KEY)
    content = llm_response.content
    if not stored or content is None or any(part.function_call for part in content.parts or []):
        return None
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(text=stored)]))
