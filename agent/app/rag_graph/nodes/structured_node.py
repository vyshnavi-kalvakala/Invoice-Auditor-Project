from datetime import date
from sqlalchemy import select, func
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from app.rag_graph.state import RagState
from app.connections.postgres_config import SessionLocal
from app.database.models import InvoiceAudit

def structured_node(state: RagState):
    """Retrieve structured invoice from the audit table from postgresql"""
    intent = state.get("structured_intent")

    if intent == "vendor_list":
        with SessionLocal() as session:
            vendors = session.execute(
                select(InvoiceAudit.vendor_name)
                .where(InvoiceAudit.vendor_name.is_not(None))
                .where(func.trim(InvoiceAudit.vendor_name) != "")
                .distinct()
                .order_by(InvoiceAudit.vendor_name)
            ).scalars().all()

        if not vendors:
            return {
                "structured_data": [],
                "answer": "No vendors were found in the processed invoices.",
            }

        return {
            "structured_data": [
                {"vendor_name": vendor} for vendor in vendors
            ]
        }

    if intent == "tax_total_by_year":
        year = state.get("query_year") or date.today().year
        start_date = date(year, 1, 1)
        end_date = date(year + 1, 1, 1)

        with SessionLocal() as session:
            rows = session.execute(
                select(
                    InvoiceAudit.currency,
                    func.sum(InvoiceAudit.tax_amount),
                    func.count(InvoiceAudit.invoice_id),
                )
                .where(InvoiceAudit.invoice_date >= start_date)
                .where(InvoiceAudit.invoice_date < end_date)
                .where(InvoiceAudit.tax_amount.is_not(None))
                .group_by(InvoiceAudit.currency)
                .order_by(InvoiceAudit.currency)
            ).all()

        if not rows:
            return {
                "structured_data": [],
                "answer": (
                    f"No invoices with recorded tax were found for {year}."
                ),
            }

        return {
            "structured_data": [
                {
                    "year": year,
                    "currency": currency or "Unknown currency",
                    "tax_total": str(total),
                    "invoice_count": count,
                }
                for currency, total, count in rows
            ]
        }
    
    invoice_id = state.get('invoice_id',None)

    with SessionLocal() as session:
        statement = (
            select(InvoiceAudit)
            .options(selectinload(InvoiceAudit.line_items))
            .options(selectinload(InvoiceAudit.discrepancies))
            .options(selectinload(InvoiceAudit.feedback))
            .where(InvoiceAudit.invoice_id == invoice_id)
        )

        invoice = session.execute(statement).scalar_one_or_none()

        if invoice is None:
                return { 
                    "structured_data": {},
                    "answer": f"No invoice found for ID: {invoice_id}."
                }

        invoice_data = {
            "invoice_id": str(invoice.invoice_id),
            "invoice_number": invoice.invoice_number,
            "vendor_name": invoice.vendor_name,
            "po_number": invoice.po_number,
            "invoice_date": (invoice.invoice_date.isoformat() if invoice.invoice_date else None),
            "currency": invoice.currency,
            "subtotal": (str(invoice.subtotal) if invoice.subtotal else None),
            "tax_amount": (str(invoice.tax_amount) if invoice.tax_amount else None),
            "total_amount": (str(invoice.total_amount) if invoice.total_amount is not None else None),
            "validation_status": invoice.validation_status,
            "recommendation": invoice.recommendation,
            "line_items": [
                {
                    "line_item_id": str(item.id),
                    "line_number": item.line_number,
                    "item_code": item.item_code,
                    "description": item.description,
                    "quantity": (str(item.quantity) if item.quantity else None),
                    "unit_price": (str(item.unit_price) if item.unit_price else None),
                    "line_total": (str(item.line_total) if item.line_total else None),
                }
                for item in invoice.line_items
            ],

            "discrepancies": [
                {
                    "discrepancy_id": discrepancy.id,
                    "field_name": discrepancy.field_name,
                    "invoice_value": discrepancy.invoice_value,
                    "erp_value": discrepancy.erp_value,
                    "discrepancy_pct": (str(discrepancy.deviation_pct) if discrepancy.deviation_pct else None),
                    "severity": discrepancy.severity,
                    "detected_at": (discrepancy.detected_at.isoformat() if discrepancy.detected_at else None),
                }
                for discrepancy in invoice.discrepancies
            ],
            "human_feedback": [
                {
                    "feedback_id": feedback.id,
                    "field_name": feedback.field_name,
                    "original_value": feedback.original_value,
                    "corrected_value": feedback.corrected_value,
                    "corrected_by": feedback.corrected_by,
                    "corrected_at": (feedback.corrected_at.isoformat() if feedback.corrected_at else None),
                    "revalidated": feedback.revalidated,
                }
                for feedback in invoice.feedback
            ]
        }

        print(invoice_data)

        return {"structured_data": invoice_data}