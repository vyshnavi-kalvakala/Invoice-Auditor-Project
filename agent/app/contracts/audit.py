from decimal import Decimal
from typing import Any, Literal

from pydantic import Field

from app.contracts.base import ContractModel
from app.contracts.invoice import StructuredInvoice


class ValidationCheck(ContractModel):
    check: str = Field(min_length=1, max_length=128)
    passed: bool
    message: str = Field(min_length=1)


class Discrepancy(ContractModel):
    field_name: str = Field(min_length=1, max_length=128)
    invoice_value: str | None = None
    erp_value: str | None = None
    deviation_pct: Decimal | None = None
    severity: Literal["low", "medium", "high"] = "high"
    message: str | None = None


class AuditRequest(ContractModel):
    invoice_id: str | None = Field(default=None, max_length=128)
    mode: Literal["initial", "revalidation"]
    invoice: StructuredInvoice
    source_language: str = Field(min_length=2, max_length=8)
    translation_confidence: float = Field(ge=0.0, le=1.0)


class AuditResult(ContractModel):
    missing_fields: list[str] = Field(default_factory=list)
    checks: list[ValidationCheck] = Field(default_factory=list)
    discrepancies: list[Discrepancy] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    validation_status: Literal["passed", "partial", "failed"]
    recommendation: Literal["approve", "manual_review", "reject"]
    report: dict[str, Any] = Field(default_factory=dict)
