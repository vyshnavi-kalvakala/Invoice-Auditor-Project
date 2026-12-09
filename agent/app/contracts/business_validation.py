from typing import Any, Literal

from pydantic import Field

from app.contracts.audit import Discrepancy, ValidationCheck
from app.contracts.base import ContractModel
from app.contracts.invoice import StructuredInvoice


class BusinessValidationRequest(ContractModel):
    invoice_data: StructuredInvoice


class BusinessValidationResult(ContractModel):
    validation_result: dict[str, Any] = Field(default_factory=dict)
    discrepancies: list[Discrepancy] = Field(default_factory=list)
    validation_status: Literal["passed", "partial", "failed"]
    recommendation: Literal["approve", "manual_review", "reject"]
    checks: list[ValidationCheck] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    po_subtotal_from_lines: str | None = None
    po_header_total_amount: str | None = None
    expected_tax: str | None = None
    expected_grand_total: str | None = None
    tax_breakdown: list[dict[str, Any]] = Field(default_factory=list)
    mock_erp_url: str | None = Field(default=None, alias="MOCK_ERP_URL")
