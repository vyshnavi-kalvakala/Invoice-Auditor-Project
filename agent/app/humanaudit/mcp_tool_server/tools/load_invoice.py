
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.connections.postgres_config import SessionLocal
from app.database.models import InvoiceAudit


def _json_value(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    return value


def load_invoice_node(state: dict[str, Any]) -> dict[str, Any]:
    invoice_id = UUID(str(state["invoice_id"]))

    session = SessionLocal()

    try:
        invoice = session.scalar(
            select(InvoiceAudit)
            .options(
                selectinload(InvoiceAudit.line_items),
                selectinload(InvoiceAudit.discrepancies),
            )
            .where(InvoiceAudit.invoice_id == invoice_id)
        )

        if invoice is None:
            raise ValueError(f"Invoice not found: {invoice_id}")

        raw = (
            invoice.extracted_raw
            if isinstance(invoice.extracted_raw, dict)
            else {}
        )

        # Reconstruct the invoice in the format expected by HITL.
        invoice_data = {
            "invoice_id": str(invoice.invoice_id),
            "invoice_number": invoice.invoice_number,
            "invoice_no": invoice.invoice_number,
            "vendor_name": invoice.vendor_name,
            "po_number": invoice.po_number,
            "invoice_date": _json_value(invoice.invoice_date),
            "currency": invoice.currency,
            "subtotal": _json_value(invoice.subtotal),
            "tax_amount": _json_value(invoice.tax_amount),
            "total_amount": _json_value(invoice.total_amount),
            "vendor_id": raw.get("vendor_id"),
            "line_items": [
                {
                    "line_item_id": item.id,
                    "line_number": item.line_number,
                    "item_code": item.item_code,
                    "description": item.description,
                    "quantity": _json_value(item.quantity),
                    "unit_price": _json_value(item.unit_price),
                    "line_total": _json_value(item.line_total),
                }
                for item in sorted(
                    invoice.line_items,
                    key=lambda item: (
                        item.line_number
                        if item.line_number is not None
                        else 10**9,
                        item.id,
                    ),
                )
            ],
        }

        # Preserve original ingestion metadata and report locations.
        original_file_path = invoice.file_path

        original_state = {
            "invoice_id": str(invoice.invoice_id),
            "invoice_data": invoice_data,
            "file_path": original_file_path,
            "file_checksum": invoice.file_checksum,
            "raw_extracted_text": invoice.raw_extracted_text or "",
            "translated_text": invoice.translated_text or "",
            "source_language": invoice.source_language or "unknown",
            "translation_confidence": (
                float(invoice.translation_confidence)
                if invoice.translation_confidence is not None
                else 0.0
            ),
            "extraction_method": invoice.extraction_method,
            "validation_status": invoice.validation_status,
            "recommendation": invoice.recommendation,
            "report_html_path": invoice.generated_html_report_path,
            "report_json_path": invoice.generated_json_report_path,
            "discrepancies": [
                {
                    "field_name": discrepancy.field_name,
                    "invoice_value": discrepancy.invoice_value,
                    "erp_value": discrepancy.erp_value,
                    "deviation_pct": _json_value(
                        discrepancy.deviation_pct
                    ),
                    "severity": discrepancy.severity,
                }
                for discrepancy in invoice.discrepancies
            ],
        }

        # Do not fabricate an invoice path: it determines the report filename.
        return {
            **state,
            "original_invoice": invoice_data,
            "original_ingestion_state": original_state,
            "invoice_data": invoice_data,
            "file_path": original_state["file_path"],
            "file_checksum": invoice.file_checksum,
            "report_html_path": original_state["report_html_path"],
            "report_json_path": original_state["report_json_path"],
        }

    finally:
        session.close()
