
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.connections.postgres_config import SessionLocal
from app.database.models import (
    InvoiceAudit,
    Discrepancy,
    HumanFeedback,
)


HEADER_FIELDS = {
    "invoice_number",
    "vendor_name",
    "po_number",
    "invoice_date",
    "currency",
    "subtotal",
    "tax_amount",
    "total_amount",
}

LINE_FIELDS = {
    "item_code",
    "description",
    "quantity",
    "unit_price",
    "line_total",
}

NUMERIC_HEADER = {"subtotal", "tax_amount", "total_amount"}
NUMERIC_LINE = {"quantity", "unit_price", "line_total"}


def _decimal(value: Any) -> Decimal | None:
    """Convert a value to a finite Decimal."""
    if value is None or value == "":
        return None

    try:
        result = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"Invalid decimal value: {value}") from exc

    if not result.is_finite():
        raise ValueError(f"Non-finite decimal value: {value}")

    return result


def _date(value: Any):
    """Convert supported date values to Python date objects."""
    if value is None or value == "":
        return None

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    try:
        return date.fromisoformat(str(value)[:10])
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Invalid invoice_date: {value}") from exc


def _field_value(
    field: str,
    value: Any,
    *,
    line: bool = False,
) -> Any:
    """Convert values according to the destination database column."""
    numeric_fields = NUMERIC_LINE if line else NUMERIC_HEADER

    if field in numeric_fields:
        return _decimal(value)

    if not line and field == "invoice_date":
        return _date(value)

    return value


def _json_safe(value: Any) -> Any:
    """Convert values into JSONB-compatible values."""
    if isinstance(value, dict):
        return {
            str(key): _json_safe(item)
            for key, item in value.items()
        }

    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]

    if isinstance(value, (date, datetime)):
        return value.isoformat()

    if isinstance(value, (Decimal, UUID)):
        return str(value)

    return value


def persist_review_node(state: dict[str, Any]) -> dict[str, Any]:
    """
    Persist a successfully revalidated HITL review.

    The following database changes occur in one transaction:
      - Invoice header corrections
      - Invoice line-item corrections
      - extracted_raw synchronization
      - Discrepancy snapshot replacement
      - Human feedback revalidation flags
      - Generated HTML/JSON report paths
    """

    # ---------------------------------------------------------
    # 1. Validate the incoming graph state
    # ---------------------------------------------------------

    invoice_id = UUID(str(state["invoice_id"]))

    corrected = state.get("corrected_invoice")
    if not isinstance(corrected, dict):
        raise ValueError("corrected_invoice is missing or invalid")

    feedback_ids = state.get("feedback_ids") or []
    if not feedback_ids:
        raise ValueError("feedback_ids missing")

    try:
        feedback_ids = [int(value) for value in feedback_ids]
    except (TypeError, ValueError) as exc:
        raise ValueError("feedback_ids must contain integer IDs") from exc

    if len(feedback_ids) != len(set(feedback_ids)):
        raise ValueError("Duplicate feedback IDs supplied")

    status = state.get("validation_status")
    recommendation = state.get("recommendation")

    discrepancies = state.get("discrepancies") or []
    if not isinstance(discrepancies, list):
        raise ValueError("discrepancies must be a list")

    # Require the current revalidation to provide both report paths.
    report_json_path = state.get("report_json_path")
    report_html_path = state.get("report_html_path")

    if not report_json_path or not report_html_path:
        raise ValueError(
            "Generated report paths are missing from HITL state"
        )

    corrected_lines = corrected.get("line_items", [])

    if not isinstance(corrected_lines, list):
        raise ValueError("corrected_invoice.line_items must be a list")

    line_ids = []

    for item in corrected_lines:
        if not isinstance(item, dict):
            raise ValueError(
                "Each corrected line item must be a dictionary"
            )

        if "line_item_id" not in item:
            raise ValueError(
                "Corrected line item is missing line_item_id"
            )

        try:
            line_ids.append(int(item["line_item_id"]))
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"Invalid line_item_id: {item['line_item_id']}"
            ) from exc

    if len(line_ids) != len(set(line_ids)):
        raise ValueError("Duplicate line_item_id in corrections")

    # ---------------------------------------------------------
    # 2. Load the invoice and perform transactional updates
    # ---------------------------------------------------------
    session = SessionLocal()

    try:
        invoice = session.scalar(
            select(InvoiceAudit)
            .options(selectinload(InvoiceAudit.line_items))
            .where(InvoiceAudit.invoice_id == invoice_id)
            .with_for_update()
        )

        if invoice is None:
            raise ValueError(f"Invoice not found: {invoice_id}")

        # Update invoice header fields.
        for field in HEADER_FIELDS:
            if field in corrected:
                setattr(
                    invoice,
                    field,
                    _field_value(field, corrected[field]),
                )

        # vendor_id has no dedicated InvoiceAudit column.
        # Preserve it in extracted_raw when supplied.
        raw = dict(invoice.extracted_raw or {})

        if "vendor_id" in corrected:
            raw["vendor_id"] = corrected["vendor_id"]

        # -----------------------------------------------------
        # 3. Update actual database line items by primary key
        # -----------------------------------------------------
        lines_by_id = {
            int(item.id): item
            for item in invoice.line_items
        }

        for corrected_line, line_id in zip(corrected_lines, line_ids):
            db_line = lines_by_id.get(line_id)

            if db_line is None:
                raise ValueError(
                    f"Line item {line_id} does not belong "
                    f"to invoice {invoice_id}"
                )

            for field in LINE_FIELDS:
                if field in corrected_line:
                    setattr(
                        db_line,
                        field,
                        _field_value(
                            field,
                            corrected_line[field],
                            line=True,
                        ),
                    )

        # Update validation outcome.
        invoice.validation_status = str(status)[:32]
        invoice.recommendation = str(recommendation)[:32]

        # Update report locations with the paths returned by
        # generate_report_node.
        invoice.generated_json_report_path = str(report_json_path)
        invoice.generated_html_report_path = str(report_html_path)

        # -----------------------------------------------------
        # 4. Synchronize extracted_raw with canonical values
        # -----------------------------------------------------
        for field in HEADER_FIELDS:
            if field in corrected:
                raw[field] = _json_safe(corrected[field])

        raw["line_items"] = [
            {
                "line_item_id": int(item.id),
                "line_number": item.line_number,
                "item_code": item.item_code,
                "description": item.description,
                "quantity": (
                    str(item.quantity)
                    if item.quantity is not None else None
                ),
                "unit_price": (
                    str(item.unit_price)
                    if item.unit_price is not None else None
                ),
                "line_total": (
                    str(item.line_total)
                    if item.line_total is not None else None
                ),
            }
            for item in sorted(
                invoice.line_items,
                key=lambda item: (
                    item.line_number
                    if item.line_number is not None else 10**9,
                    item.id,
                ),
            )
        ]

        invoice.extracted_raw = _json_safe(raw)

        # -----------------------------------------------------
        # 5. Replace the discrepancy snapshot
        # -----------------------------------------------------
        session.query(Discrepancy).filter(
            Discrepancy.invoice_id == invoice_id
        ).delete(synchronize_session=False)

        for item in discrepancies:
            if not isinstance(item, dict):
                raise ValueError(
                    "Each discrepancy must be a dictionary"
                )

            expected_value = item.get(
                "erp_value",
                item.get("expected_value"),
            )

            session.add(
                Discrepancy(
                    invoice_id=invoice_id,
                    field_name=str(
                        item.get("field_name", "unknown")
                    )[:64],
                    invoice_value=(
                        str(item["invoice_value"])
                        if item.get("invoice_value") is not None
                        else None
                    ),
                    erp_value=(
                        str(expected_value)
                        if expected_value is not None
                        else None
                    ),
                    deviation_pct=_decimal(
                        item.get("deviation_pct")
                    ),
                    severity=str(
                        item.get("severity", "high")
                    )[:16],
                )
            )

        # -----------------------------------------------------
        # 6. Mark only this invoice's unprocessed feedback rows
        # -----------------------------------------------------
        feedback_rows = session.scalars(
            select(HumanFeedback).where(
                HumanFeedback.invoice_id == invoice_id,
                HumanFeedback.id.in_(feedback_ids),
                HumanFeedback.revalidated.is_(False),
            )
        ).all()

        found_ids = {int(row.id) for row in feedback_rows}

        if found_ids != set(feedback_ids):
            raise ValueError(
                "Feedback IDs are missing, already revalidated, "
                "or do not belong to this invoice"
            )

        for feedback in feedback_rows:
            feedback.revalidated = True

        # -----------------------------------------------------
        # 7. Commit all PostgreSQL changes together
        # -----------------------------------------------------
        session.flush()

        persisted_json_path = invoice.generated_json_report_path
        persisted_html_path = invoice.generated_html_report_path

        session.commit()

        return {
            **state,
            "review_persisted": True,
            "review_status": "validation_passed",
            "status": "review_persisted",
            "persisted_report_json_path": persisted_json_path,
            "persisted_report_html_path": persisted_html_path,
        }

    except Exception:
        session.rollback()
        raise

    finally:
        session.close()
