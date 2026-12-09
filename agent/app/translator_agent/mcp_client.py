import os

from app.mcp_logging import call_tool_logged
from app.security.internal_auth import authenticated_mcp_client

from app.contracts.translation import TranslationRequest, TranslationResult


async def translate_invoice_via_mcp(request: TranslationRequest) -> TranslationResult:
    url = os.getenv("MCP_TRANSLATOR_URL", "http://agent:8000/mcp/translator/")
    async with authenticated_mcp_client(url) as client:
        result = await call_tool_logged(
            client,
            "translator",
            "translate_invoice",
            {"raw_text": request.raw_text},
        )
    if result.structured_content is None:
        raise RuntimeError("translate_invoice returned no structured content.")
    return TranslationResult.model_validate(result.structured_content)
