import asyncio
import os
from typing import Any

from app.mcp_logging import call_tool_logged
from app.security.internal_auth import authenticated_mcp_client
from pydantic_core import to_jsonable_python


async def call_rag_tool(name: str, state: dict[str, Any]) -> dict[str, Any]:
    url = os.getenv("MCP_RAG_URL", "http://agent:8000/mcp/rag/")
    # Chat messages are LangGraph bookkeeping that the tools never read.
    arguments = {"state": to_jsonable_python(
        {key: value for key, value in state.items() if key != "messages"},
        fallback=str,
    )}
    async with authenticated_mcp_client(url) as client:
        result = await call_tool_logged(client, "rag", name, arguments)
    if result.structured_content is None:
        raise RuntimeError(f"{name} returned no structured content.")
    return result.structured_content


def call_rag_tool_sync(name: str, state: dict[str, Any]) -> dict[str, Any]:
    """Blocking variant; must be called from a worker thread, not the event loop."""
    return asyncio.run(call_rag_tool(name, state))
