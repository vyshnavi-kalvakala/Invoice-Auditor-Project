from typing import Any

from pydantic import Field

from app.contracts.base import ContractModel


class OrchestrationRequest(ContractModel):
    file_path: str = Field(min_length=1, max_length=1024)
    file_checksum: str = Field(min_length=1, max_length=64)
    metadata_path: str | None = Field(default=None, max_length=1024)


class OrchestrationResult(ContractModel):
    state: dict[str, Any]
