from typing import Any, TypedDict


class HumanAuditState(TypedDict, total=False):
    # Request
    invoice_id: str
    corrected_by: str
    corrections: dict[str, Any]
    revalidate: bool
    # Loaded canonical data
    original_invoice: dict[str, Any]
    original_ingestion_state: dict[str, Any]
    canonical_invoice_text: str

    # Feedback
    feedback_recorded: bool
    feedback_ids: list[int]
    feedback_records: list[dict[str, Any]]

    # Revalidation
    corrected_invoice: dict[str, Any]
    validation_result: dict[str, Any]
    validation_status: str
    recommendation: str
    discrepancies: list[dict[str, Any]]
    checks: list[dict[str, Any]]
    missing_fields: list[str]
    errors: list[str]

    # Report
    report: dict[str, Any]
    report_json_path: str
    report_html_path: str
    file_path:str

    # Persistence / indexing
    review_status: str
    review_persisted: bool
    refresh_index: bool
    corrected_data: str

