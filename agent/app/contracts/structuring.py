from typing import Any

from pydantic import Field

from app.contracts.base import ContractModel
from app.contracts.invoice import StructuredInvoice


class StructuringRequest(ContractModel):
    text: str = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class MetadataConflict(ContractModel):
    field_name: str = Field(min_length=1, max_length=128)
    invoice_value: str
    metadata_value: str


class StructuringResult(ContractModel):
    invoice_data: StructuredInvoice
    metadata_conflicts: list[MetadataConflict] = Field(default_factory=list)
    structure_cache_hit: bool = False
