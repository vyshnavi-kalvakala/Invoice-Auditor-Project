import json
import logging
from decimal import Decimal
from datetime import date, datetime
from uuid import UUID
from typing import Any

from sqlalchemy import select

from app.connections.postgres_config import SessionLocal
from app.database.models import (
    InvoiceAudit,
    InvoiceLineItem,
    HumanFeedback,
)

logger = logging.getLogger(__name__)


def _to_string(value: Any) -> str | None:
    """Convert values to strings for the human_feedback table."""
    if value is None:
        return None

    if isinstance(value, (dict, list)):
        return json.dumps(
            value,
            ensure_ascii=False,
            default=str,
        )

    if isinstance(value, (date, datetime, Decimal, UUID)):
        return str(value)

    return str(value)


def save_feedback_node(state: dict) -> dict:
    """
    Save auditor-proposed corrections ONLY to audit.human_feedback.

    This function does not update:
      - audit.invoice_audit
      - audit.invoice_line_items
      - audit.discrepancies

    Expected state:
    {
        "invoice_id": "...",
        "corrected_by": "auditor_001",
        "corrections": {
            "invoice_fields": {
                "vendor_name": "ABC Supplies",
                "subtotal": 5000
            },
            "line_items": [
                {
                    "line_item_id": 102,
                    "changes": {
                        "quantity": 10,
                        "unit_price": 500
                    }
                }
            ]
        }
    }
    """

    invoice_id = state["invoice_id"]
    corrected_by = state.get("corrected_by", "unknown")
    corrections = state.get("corrections", {})

    invoice_corrections = corrections.get("invoice_fields", {})
    line_item_corrections = corrections.get("line_items", [])

    feedback_ids = []

    with SessionLocal() as session:
        try:
            # Read-only lookup of the existing invoice.
            invoice = session.execute(
                select(InvoiceAudit).where(
                    InvoiceAudit.invoice_id == invoice_id
                )
            ).scalar_one_or_none()

            if invoice is None:
                raise ValueError(
                    f"Invoice not found: {invoice_id}"
                )

            feedback_records = []

            # Record proposed invoice-field corrections.
            for field_name, corrected_value in invoice_corrections.items():
                if not hasattr(InvoiceAudit, field_name):
                    raise ValueError(
                        f"Unsupported invoice field: {field_name}"
                    )

                original_value = getattr(invoice, field_name)

                feedback_records.append(
                    HumanFeedback(
                        invoice_id=invoice.invoice_id,
                        field_name=field_name,
                        original_value=_to_string(original_value),
                        corrected_value=_to_string(corrected_value),
                        corrected_by=corrected_by,
                        revalidated=False,
                    )
                )

            # Record proposed line-item corrections.
            for item_correction in line_item_corrections:
                line_item_id = item_correction.get("line_item_id")
                changes = item_correction.get("changes", {})

                if line_item_id is None:
                    raise ValueError(
                        "Each line-item correction requires line_item_id"
                    )

                line_item = session.execute(
                    select(InvoiceLineItem).where(
                        InvoiceLineItem.id == line_item_id,
                        InvoiceLineItem.invoice_id == invoice.invoice_id,
                    )
                ).scalar_one_or_none()

                if line_item is None:
                    raise ValueError(
                        f"Line item {line_item_id} does not belong "
                        f"to invoice {invoice_id}"
                    )

                for field_name, corrected_value in changes.items():
                    if field_name not in {
                        "item_code",
                        "description",
                        "quantity",
                        "unit_price",
                        "line_total",
                    }:
                        raise ValueError(
                            f"Unsupported line-item field: {field_name}"
                        )

                    original_value = getattr(line_item, field_name)

                    feedback_records.append(
                        HumanFeedback(
                            invoice_id=invoice.invoice_id,
                            field_name=(
                                f"line_items[{line_item_id}].{field_name}"
                            ),
                            original_value=_to_string(original_value),
                            corrected_value=_to_string(corrected_value),
                            corrected_by=corrected_by,
                            revalidated=False,
                        )
                    )

            # The only writes performed by this function are INSERTs
            # into audit.human_feedback.
            session.add_all(feedback_records)
            session.flush()

            feedback_ids = [record.id for record in feedback_records]

            session.commit()

            logger.info(
                "Saved %s human feedback records for invoice %s",
                len(feedback_ids),
                invoice_id,
            )

            return {
                **state,
                "feedback_recorded": True,
                "feedback_ids": feedback_ids,
                "feedback_count": len(feedback_ids),
                "feedback_status": "recorded",
            }

        except Exception:
            session.rollback()
            logger.exception(
                "Failed to save human feedback for invoice %s",
                invoice_id,
            )
            raise
