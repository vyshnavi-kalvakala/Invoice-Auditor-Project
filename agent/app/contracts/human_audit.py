from typing import Any, Literal

from pydantic import Field

from app.contracts.base import ContractModel


class LineItemCorrection(ContractModel):
    line_item_id: int
    changes: dict[str, Any] = Field(default_factory=dict)


class HumanCorrections(ContractModel):
    invoice_fields: dict[str, Any] = Field(default_factory=dict)
    line_items: list[LineItemCorrection] = Field(default_factory=list)


class HumanAuditRequest(ContractModel):
    invoice_id: str = Field(min_length=1, max_length=128)
    corrected_by: str = Field(min_length=1, max_length=128)
    corrections: HumanCorrections
    revalidate: bool = True


class HumanAuditResult(ContractModel):
    invoice_id: str
    feedback_recorded: bool
    feedback_ids: list[int] = Field(default_factory=list)
    review_persisted: bool = False
    validation_status: str | None = None
    recommendation: str | None = None
    report_json_path: str | None = None
    report_html_path: str | None = None
    index_status: Literal["not_requested", "success", "failed"] = "not_requested"
    index_error: str | None = None