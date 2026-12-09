import os

from app.mcp_logging import call_tool_logged
from app.security.internal_auth import authenticated_mcp_client

from app.contracts.business_validation import BusinessValidationRequest, BusinessValidationResult


async def validate_invoice_via_mcp(
    request: BusinessValidationRequest,
) -> BusinessValidationResult:
    url = os.getenv("MCP_VALIDATOR_URL", "http://agent:8000/mcp/validator/")
    async with authenticated_mcp_client(url) as client:
        result = await call_tool_logged(
            client,
            "business_validation",
            "validate_invoice",
            {"request": request.model_dump(mode="json", by_alias=True)},
        )
    if result.structured_content is None:
        raise RuntimeError("validate_invoice returned no structured content.")
    return BusinessValidationResult.model_validate(result.structured_content)
