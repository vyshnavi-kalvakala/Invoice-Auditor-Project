import os

from app.mcp_logging import call_tool_logged
from app.security.internal_auth import authenticated_mcp_client

from app.contracts.extraction import ExtractionRequest, ExtractionResult


async def harvest_invoice_via_mcp(
    request: ExtractionRequest,
    *,
    server_url: str | None = None,
) -> ExtractionResult:
    """Invoke data_harvester and validate its structured response contract."""
    mcp_url = server_url or os.getenv(
        "MCP_EXTRACTOR_URL",
        "http://agent:8000/mcp/extractor/",
    )
    async with authenticated_mcp_client(mcp_url) as client:
        result = await call_tool_logged(
            client,
            "extractor",
            "data_harvester",
            request.model_dump(exclude_none=True),
        )

    if result.structured_content is None:
        raise RuntimeError("data_harvester returned no structured content.")

    return ExtractionResult.model_validate(result.structured_content)
