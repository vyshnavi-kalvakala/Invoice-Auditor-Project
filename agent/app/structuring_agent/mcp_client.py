import os

from app.mcp_logging import call_tool_logged
from app.security.internal_auth import authenticated_mcp_client

from app.contracts.structuring import StructuringRequest, StructuringResult


async def structure_invoice_via_mcp(request: StructuringRequest) -> StructuringResult:
    url = os.getenv("MCP_STRUCTURER_URL", "http://agent:8000/mcp/structurer/")
    async with authenticated_mcp_client(url) as client:
        result = await call_tool_logged(
            client,
            "structuring",
            "structure_invoice",
            request.model_dump(mode="json"),
        )
    if result.structured_content is None:
        raise RuntimeError("structure_invoice returned no structured content.")
    return StructuringResult.model_validate(result.structured_content)
