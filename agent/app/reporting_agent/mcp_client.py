import os

from app.mcp_logging import call_tool_logged
from app.security.internal_auth import authenticated_mcp_client

from app.contracts.reporting import ReportingRequest, ReportingResult


async def generate_report_via_mcp(request: ReportingRequest) -> ReportingResult:
    url = os.getenv("MCP_REPORTER_URL", "http://agent:8000/mcp/reporter/")
    async with authenticated_mcp_client(url) as client:
        result = await call_tool_logged(
            client,
            "reporting",
            "generate_report",
            {"request": request.model_dump(mode="json", by_alias=True)},
        )
    if result.structured_content is None:
        raise RuntimeError("generate_report returned no structured content.")
    return ReportingResult.model_validate(result.structured_content)
