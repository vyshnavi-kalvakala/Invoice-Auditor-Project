from typing import Any

from pydantic import Field

from app.contracts.base import ContractModel


class AgentError(ContractModel):
    code: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1)
    retryable: bool = False
    details: dict[str, Any] = Field(default_factory=dict)
