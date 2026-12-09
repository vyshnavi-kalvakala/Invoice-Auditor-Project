import json
import logging
import uuid
from app.connections.checkpointer import (
    mark_checksum_processed,
)
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connections.postgres_config import SessionLocal
from app.database.models import (
    InvoiceAudit,
    InvoiceLineItem,
    Discrepancy,
)
from app.rag.index_documents import index_invoice_documents

logger = logging.getLogger(__name__)


def _first(state: dict, *keys: str, default=None):
    """Return the first present, non-None state value."""
    for key in keys:
        value = state.get(key)
        if value is not None:
            return value
    return default


def _as_dict(value: Any) -> dict:
    """Convert JSON strings or dictionaries to dictionaries."""
    if isinstance(value, dict):
        return value

    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}

    return {}


def _as_list(value: Any) -> list:
    """Convert supported JSON values to lists."""
    if isinstance(value, list):
        return value

    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []

    return []


def _decimal(value: Any):
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value).replace(",", "").strip())
    except Exception:
        return None


def _date(value: Any):
    if not value:
        return None

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    try:
        return date.fromisoformat(str(value)[:10])
    except (ValueError, TypeError):
        return None


def _json_safe(value: Any):
    """Make state values serializable by PostgreSQL JSONB."""
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}

    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]

    if isinstance(value, (date, datetime)):
        return value.isoformat()

    if isinstance(value, (Decimal, uuid.UUID)):
        return str(value)

    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")

    return value


def _checksum(state: dict) -> str:
    checksum = state.get("file_checksum")

    if not checksum:
        raise ValueError(
            "Missing file_checksum in invoice processing state"
        )

    return str(checksum)



def _get_invoice_data(state: dict) -> dict:
    value = state.get("invoice_data")
    return value if isinstance(value, dict) else {}


def _get_validation(state: dict) -> dict:
    value = state.get("validation_result")
    return value if isinstance(value, dict) else {}


def _get_line_items(invoice: dict, state: dict) -> list:
    items = invoice.get("line_items")
    return items if isinstance(items, list) else []


def _get_discrepancies(validation: dict, state: dict) -> list:
    # validate.py returns top-level discrepancies as well.
    items = state.get("discrepancies")

    if isinstance(items, list):
        return items

    items = validation.get("discrepancies")
    return items if isinstance(items, list) else []


def persist_invoice(state: dict) -> dict:
    """
    Persist invoice, line items and discrepancies.

    This is a synchronous LangGraph node using SQLAlchemy.
    It expects SessionLocal to be a configured session factory.
    """
    raw_text = str(
        _first(
            state,
            "raw_extracted_text",
            "raw_text",
            "extracted_text",
            default="",
        )
        or ""
    )

    translated_text = str(
        _first(state, "translated_text", default="") or ""
    )

    file_path = str(
        _first(state, "file_path", "source_file", default="") or ""
    )

    invoice = _get_invoice_data(state)
    validation = _get_validation(state)

    # Handle graphs that store validation status at the top level.
    status = _first(
        validation,
        "validation_status",
        "status",
        default=_first(state, "validation_status", default="PENDING"),
    )

    recommendation = _first(
        validation,
        "recommendation",
        default=_first(state, "recommendation", default="REVIEW"),
    )

    checksum = _checksum(state)

    line_items = _get_line_items(invoice, state)
    discrepancies = _get_discrepancies(validation, state)

    source_language = _first(
        state, "source_language", "detected_language"
    )
    generated_html_report_path=_first(
    state,
    "report_html_path",
    "generated_html_report_path",
    ),
    generated_json_report_path=_first(
        state,
        "report_json_path",
        "generated_json_report_path",
    ),

    # Do not silently treat a missing invoice number or vendor as valid.
    invoice_number = _first(
        invoice, "invoice_number", "invoice_no"
    )
    vendor_name = _first(
        invoice, "vendor_name", "vendor"
    )
    po_number = _first(
        invoice, "po_number", "purchase_order_number", "po_no"
    )
    session: Session = SessionLocal()

    try:
        # Idempotency: do not insert a second invoice for the same checksum.
        existing = session.scalar(
            select(InvoiceAudit).where(
                InvoiceAudit.file_checksum == checksum
            )
        )

        
        if existing:
            logger.info(
                "Invoice already exists: invoice_id=%s, checksum=%s",
                existing.invoice_id,
                checksum,
            )

            mark_checksum_processed(
                checksum,
                str(existing.invoice_id),
            )

            return {
                "invoice_id": str(existing.invoice_id),
                "index_status": "already_indexed",
                "indexed_invoice_id": str(existing.invoice_id),
                "file_path": existing.file_path,
                "report_html_path": existing.generated_html_report_path,
                "report_json_path": existing.generated_json_report_path,
                "index_error": None,
            }

        invoice_id = uuid.uuid4()
        audit = InvoiceAudit(
            invoice_id=invoice_id,
            file_path=file_path or None,
            file_checksum=checksum,
            extraction_method=_first(
                state, "extraction_method", default=None
            ),
            raw_extracted_text=raw_text or None,
            generated_html_report_path=_first(
            state,
            "report_html_path",
            "generated_html_report_path",
            ),
            generated_json_report_path=_first(
                state,
                "report_json_path",
                "generated_json_report_path",
            ),
            translated_text=translated_text or None,
            source_language=(
                str(source_language)[:8]
                if source_language else None
            ),
            translation_confidence=_decimal(
                _first(state, "translation_confidence")
            ),
            invoice_number=(
                str(invoice_number)[:64]
                if invoice_number else None
            ),
            vendor_name=(
                str(vendor_name)[:255]
                if vendor_name else None
            ),
            po_number=(
                str(po_number)[:64] if po_number else None
            ),
            invoice_date=_date(
                _first(invoice, "invoice_date", "date")
            ),
            currency=(
                str(invoice["currency"])[:3]
                if invoice.get("currency") else None
            ),
            subtotal=_decimal(invoice.get("subtotal")),
            tax_amount=_decimal(
                _first(invoice, "tax_amount", "total_tax")
            ),
            total_amount=_decimal(
                _first(invoice, "total_amount", "grand_total")
            ),
            validation_status=str(status)[:32] if status else None,
            recommendation=(
                str(recommendation)[:32]
                if recommendation else None
            ),
            extracted_raw=_json_safe(
                _first(
                    state,
                    "extracted_raw",
                    "extracted_data",
                    default=invoice,
                )
            ),
            thread_id=str(
                _first(state, "thread_id", default="") or ""
            )[:128] or None,
        )
        result=session.add(audit)

        #Flush to establish the parent row before adding child records.
        session.flush()

        for index, item in enumerate(line_items, start=1):
            if not isinstance(item, dict):
                continue

            session.add(
                InvoiceLineItem(
                    invoice_id=audit.invoice_id,
                    line_number=_first(
                        item, "line_number", "line_no",
                        default=index,
                    ),
                    item_code=_first(
                        item, "item_code", "sku", "product_code"
                    ),
                    description=_first(
                        item, "description", "item_description"
                    ),
                    quantity=_decimal(item.get("quantity")),
                    unit_price=_decimal(
                        _first(item, "unit_price", "price")
                    ),
                    line_total=_decimal(
                        _first(
                            item,
                            "line_total",
                            "total",
                            "amount",
                        )
                    ),
                )
            )

        for item in discrepancies:
            if not isinstance(item, dict):
                continue

            session.add(
                Discrepancy(
                    invoice_id=audit.invoice_id,
                    field_name=str(
                        _first(
                            item,
                            "field_name",
                            "field",
                            "name",
                            default="unknown",
                        )
                    )[:64],
                    invoice_value=(
                        str(item["invoice_value"])
                        if item.get("invoice_value") is not None
                        else None
                    ),
                    erp_value=(
                        str(item["erp_value"])
                        if item.get("erp_value") is not None
                        else None
                    ),
                    deviation_pct=_decimal(
                        _first(
                            item,
                            "deviation_pct",
                            "deviation_percent",
                        )
                    ),
                    severity=(
                        str(item["severity"])[:16]
                        if item.get("severity") else None
                    ),
                )
            )

        session.commit()

        # PostgreSQL commit succeeded. Now cache the checksum in Redis.
        mark_checksum_processed(
            checksum,
            str(audit.invoice_id),
        )

        logger.info(
            "Invoice indexed successfully: invoice_id=%s, "
            "checksum=%s, line_items=%d, discrepancies=%d",
            audit.invoice_id,
            checksum,
            len(line_items),
            len(discrepancies),
        )

        return {
            "invoice_id": str(audit.invoice_id),
            "index_status": "success",
            "indexed_invoice_id": str(audit.invoice_id),
            "index_error": None,
        }


    except Exception as exc:
        session.rollback()
        logger.exception("Failed to index invoice")

        # Propagate the failure so LangGraph does not mistake
        # a failed database write for a successful indexing operation.
        raise RuntimeError(
            f"Invoice indexing failed: {type(exc).__name__}: {exc}"
        ) from exc

    finally:
        session.close()


def index_invoice(state: dict) -> dict:
    invoice_id = state.get("invoice_id")
    translated_invoice_text = str(
        state.get("translated_text")
        or state.get("raw_text")
        or ""
    )
    invoice = _get_invoice_data(state)

    report = state.get("report")
    if not isinstance(report, dict):
        report = {
            "invoice": invoice,
            "discrepancies": state.get("discrepancies", []),
            "missing_fields": state.get("missing_fields", []),
            "validation_status": state.get("validation_status"),
            "recommendation": state.get("recommendation"),
            "translation_confidence": state.get("translation_confidence"),
        }

    report_text = json.dumps(
        report,
        ensure_ascii=False,
        default=str,
        indent=2,
    )

    result = index_invoice_documents(
        invoice_id=invoice_id,
        translated_invoice_text=translated_invoice_text,
        report_text=report_text,
        vendor=_first(invoice, "vendor_name", "vendor"),
        language=_first(state, "source_language", "detected_language"),
    )

    return {
        "indexing_result": result,
    }


class PersistAndIndex:
    """Write the audit record to PostgreSQL, then index it in Qdrant."""

    def invoke(self, state: dict) -> dict:
        from app.observability import observed_span

        with observed_span("persist-and-index"):
            state = {**state, **persist_invoice(state)}
            return {**state, **index_invoice(state)}
