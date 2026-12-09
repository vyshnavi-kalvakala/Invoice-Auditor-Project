import os

from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from app.contracts.extraction import ExtractionRequest, ExtractionResult
from app.extractor_agent.mcp_tool_server.tools.data_harvester import harvest_invoice


def get_allowed_hosts() -> list[str]:
    configured = os.getenv(
        "MCP_ALLOWED_HOSTS",
        "localhost,localhost:*,127.0.0.1,127.0.0.1:*,agent,agent:*",
    )
    return [host.strip() for host in configured.split(",") if host.strip()]


extractor_mcp_server = MCPServer(
    name="invoice-extractor-tools",
    title="Invoice Extractor MCP Tools",
    description="Tools owned by the Invoice Extractor Agent.",
)


@extractor_mcp_server.tool(
    name="data_harvester",
    description="Extract text from an invoice in the configured incoming directory.",
    structured_output=True,
)
def data_harvester(
    file_path: str,
    file_checksum: str | None = None,
    metadata_path: str | None = None,
) -> ExtractionResult:
    """Run the existing extraction node through a validated MCP contract."""
    request = ExtractionRequest(
        file_path=file_path,
        file_checksum=file_checksum,
        metadata_path=metadata_path,
    )
    return harvest_invoice(request)


extractor_mcp_http_app = extractor_mcp_server.streamable_http_app(
    streamable_http_path="/",
    transport_security=TransportSecuritySettings(
        allowed_hosts=get_allowed_hosts(),
    ),
)
