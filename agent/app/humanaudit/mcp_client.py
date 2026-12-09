import asyncio
import os
from typing import Any

from app.mcp_logging import call_tool_logged
from app.security.internal_auth import authenticated_mcp_client
from pydantic_core import to_jsonable_python


async def call_human_audit_tool(name: str, state: dict[str, Any]) -> dict[str, Any]:
    url = os.getenv("MCP_HUMAN_AUDIT_URL", "http://agent:8000/mcp/human-audit/")
    async with authenticated_mcp_client(url) as client:
        result = await call_tool_logged(
            client, "human_audit", name, {"state": to_jsonable_python(state)}
        )
    if result.structured_content is None:
        raise RuntimeError(f"{name} returned no structured content.")
    return result.structured_content


def call_human_audit_tool_sync(name: str, state: dict[str, Any]) -> dict[str, Any]:
    """Blocking variant; must be called from a worker thread, not the event loop."""
    return asyncio.run(call_human_audit_tool(name, state))
