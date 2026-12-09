import logging
import time
from typing import Any

logger = logging.getLogger("agent.mcp.calls")


async def call_tool_logged(client: Any, agent: str, name: str, arguments: dict[str, Any]):
    """Call an MCP tool, logging the decision, outcome and duration (argument values are not logged)."""
    logger.info("%s -> MCP tool %s (args: %s)", agent, name, ", ".join(arguments) or "none")
    started = time.perf_counter()
    try:
        result = await client.call_tool(name, arguments)

        if getattr(result, "is_error", False):
            logger.error(
                "%s <- MCP tool %s returned an error in %.2fs",
                agent, name, time.perf_counter() - started,
            )
            return result
    except Exception as error:
        logger.error(
            "%s <- MCP tool %s failed after %.2fs: %s",
            agent, name, time.perf_counter() - started, error,
        )
        raise
    logger.info(
        "%s <- MCP tool %s ok in %.2fs",
        agent, name, time.perf_counter() - started,
    )
    return result
