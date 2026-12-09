from typing import Any

from pydantic import Field

from app.contracts.base import ContractModel
from app.contracts.business_validation import BusinessValidationResult
from app.contracts.invoice import StructuredInvoice
from app.contracts.structuring import MetadataConflict


class ReportingRequest(ContractModel):
    file_path: str = Field(min_length=1, max_length=1024)
    file_checksum: str = Field(min_length=1, max_length=64)
    metadata_path: str | None = Field(default=None, max_length=1024)
    report_revision: str | None = Field(
        default=None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$",
    )
    invoice_data: StructuredInvoice
    source_language: str = Field(min_length=2, max_length=8)
    translation_confidence: float = Field(ge=0.0, le=1.0)
    translation_was_performed: bool
    extraction_method: str = Field(min_length=1, max_length=64)
    metadata_conflicts: list[MetadataConflict] = Field(default_factory=list)
    validation: BusinessValidationResult


class ReportingResult(ContractModel):
    report: dict[str, Any]
    report_json_path: str = Field(min_length=1, max_length=2048)
    report_html_path: str = Field(min_length=1, max_length=2048)
