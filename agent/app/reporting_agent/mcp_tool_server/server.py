from mcp.server import MCPServer

from app.contracts.reporting import ReportingRequest, ReportingResult
from app.mcp_security import transport_security
from app.reporting_agent.mcp_tool_server.tools.generate_report import generate_report


reporting_mcp_server = MCPServer(
    name="invoice-reporting-tools",
    title="Invoice Reporting MCP Tools",
    description="Report generation tools owned by the Reporting Agent.",
)


@reporting_mcp_server.tool(
    name="generate_report",
    description="Generate JSON and HTML audit reports with a final recommendation.",
    structured_output=True,
)
def generate_report_tool(request: ReportingRequest) -> ReportingResult:
    validation = request.validation.model_dump(mode="json", by_alias=True)
    state = {
        "file_path": request.file_path,
        "file_checksum": request.file_checksum,
        "metadata_path": request.metadata_path,
        "report_revision": request.report_revision,
        "invoice_data": request.invoice_data.model_dump(mode="json"),
        "source_language": request.source_language,
        "translation_confidence": request.translation_confidence,
        "translation_was_performed": request.translation_was_performed,
        "was_translated": request.translation_was_performed,
        "extraction_method": request.extraction_method,
        "metadata_conflicts": [
            item.model_dump(mode="json") for item in request.metadata_conflicts
        ],
        **validation,
    }
    return ReportingResult.model_validate(generate_report(state))


reporting_mcp_http_app = reporting_mcp_server.streamable_http_app(
    streamable_http_path="/",
    transport_security=transport_security(),
)
