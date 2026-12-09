from mcp.server import MCPServer

from app.contracts.translation import TranslationResult
from app.mcp_security import transport_security
from app.translator_agent.mcp_tool_server.tools.translate_invoice import translate_invoice


translator_mcp_server = MCPServer(
    name="invoice-translator-tools",
    title="Invoice Translator MCP Tools",
    description="Translation tools owned by the Translator Agent.",
)


@translator_mcp_server.tool(
    name="translate_invoice",
    description="Detect invoice language and translate its text to English.",
    structured_output=True,
)
def translate_invoice_tool(raw_text: str) -> TranslationResult:
    output = translate_invoice({"raw_text": raw_text})
    return TranslationResult.model_validate(output)


translator_mcp_http_app = translator_mcp_server.streamable_http_app(
    streamable_http_path="/",
    transport_security=transport_security(),
)
