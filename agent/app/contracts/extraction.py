from pydantic import Field

from app.contracts.base import ContractModel


class ExtractionRequest(ContractModel):
    file_path: str = Field(min_length=1, max_length=1024)
    file_checksum: str | None = Field(default=None, min_length=1, max_length=64)
    metadata_path: str | None = Field(default=None, max_length=1024)


class ExtractionResult(ContractModel):
    raw_text: str = Field(min_length=1)
    extraction_method: str = Field(min_length=1, max_length=64)
    file_path: str = Field(min_length=1, max_length=1024)
    file_checksum: str | None = Field(default=None, min_length=1, max_length=64)
