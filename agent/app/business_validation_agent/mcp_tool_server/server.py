from mcp.server import MCPServer

from app.business_validation_agent.mcp_tool_server.tools.validate_invoice import validate_invoice
from app.contracts.business_validation import BusinessValidationRequest, BusinessValidationResult
from app.mcp_security import transport_security


validation_mcp_server = MCPServer(
    name="invoice-business-validation-tools",
    title="Invoice Business Validation MCP Tools",
    description="ERP validation tools owned by the Business Validation Agent.",
)


@validation_mcp_server.tool(
    name="validate_invoice",
    description="Validate structured invoice data against ERP records via the mock-erp API.",
    structured_output=True,
)
def validate_invoice_tool(request: BusinessValidationRequest) -> BusinessValidationResult:
    output = validate_invoice({"invoice_data": request.invoice_data.model_dump(mode="json")})
    return BusinessValidationResult.model_validate(output)


validation_mcp_http_app = validation_mcp_server.streamable_http_app(
    streamable_http_path="/",
    transport_security=transport_security(),
)
