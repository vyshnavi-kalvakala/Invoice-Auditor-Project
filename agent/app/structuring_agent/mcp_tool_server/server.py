from typing import Any

from mcp.server import MCPServer

from app.contracts.structuring import StructuringResult
from app.mcp_security import transport_security
from app.structuring_agent.mcp_tool_server.tools.structure_invoice import structure_invoice


structuring_mcp_server = MCPServer(
    name="invoice-structuring-tools",
    title="Invoice Structuring MCP Tools",
    description="Structuring tools owned by the Structuring Agent.",
)


@structuring_mcp_server.tool(
    name="structure_invoice",
    description="Convert translated invoice text into the structured invoice contract.",
    structured_output=True,
)
def structure_invoice_tool(text: str, metadata: dict[str, Any]) -> StructuringResult:
    output = structure_invoice({"translated_text": text, "metadata": metadata})
    if output.get("structure_error"):
        raise RuntimeError("Invoice structuring failed.")
    return StructuringResult.model_validate({
        "invoice_data": output.get("invoice_data"),
        "metadata_conflicts": output.get("metadata_conflicts", []),
        "structure_cache_hit": output.get("structure_cache_hit", False),
    })


structuring_mcp_http_app = structuring_mcp_server.streamable_http_app(
    streamable_http_path="/",
    transport_security=transport_security(),
)
