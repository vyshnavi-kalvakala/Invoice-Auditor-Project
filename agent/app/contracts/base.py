from pydantic import BaseModel, ConfigDict


class ContractModel(BaseModel):
    """Strict base model shared by MCP, ADK, A2A and LangGraph boundaries."""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        validate_assignment=True,
        allow_inf_nan=False,
    )
