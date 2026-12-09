from typing import Any

from mcp.server import MCPServer

from app.humanaudit.mcp_tool_server.tools.apply_corrections import apply_corrections_node
from app.humanaudit.mcp_tool_server.tools.load_invoice import load_invoice_node
from app.humanaudit.mcp_tool_server.tools.persist_review import persist_review_node
from app.humanaudit.mcp_tool_server.tools.refresh_index import refresh_index
from app.humanaudit.mcp_tool_server.tools.save_feedback import save_feedback_node
from app.mcp_security import transport_security


human_audit_mcp_server = MCPServer(
    name="invoice-human-audit-tools",
    title="Invoice Human Audit MCP Tools",
    description="Feedback, correction, persistence and indexing tools owned by the Human Audit Agent.",
)


@human_audit_mcp_server.tool(
    name="load_invoice",
    description="Load the stored invoice, line items and ingestion metadata.",
    structured_output=True,
)
def load_invoice_tool(state: dict[str, Any]) -> dict[str, Any]:
    return load_invoice_node(state)


@human_audit_mcp_server.tool(
    name="save_feedback",
    description="Record proposed human corrections in the human_feedback table.",
    structured_output=True,
)
def save_feedback_tool(state: dict[str, Any]) -> dict[str, Any]:
    return save_feedback_node(state)


@human_audit_mcp_server.tool(
    name="apply_corrections",
    description="Apply corrections to a copy of the loaded invoice.",
    structured_output=True,
)
def apply_corrections_tool(state: dict[str, Any]) -> dict[str, Any]:
    return apply_corrections_node(state)


@human_audit_mcp_server.tool(
    name="persist_review",
    description="Persist the revalidated invoice, discrepancies, report paths and feedback flags in one transaction.",
    structured_output=True,
)
def persist_review_tool(state: dict[str, Any]) -> dict[str, Any]:
    return persist_review_node(state)


@human_audit_mcp_server.tool(
    name="refresh_index",
    description="Replace the invoice's documents in the search index.",
    structured_output=True,
)
def refresh_index_tool(state: dict[str, Any]) -> dict[str, Any]:
    return refresh_index(state)


human_audit_mcp_http_app = human_audit_mcp_server.streamable_http_app(
    streamable_http_path="/",
    transport_security=transport_security(),
)
