
import json

from app.humanaudit.state import HumanAuditState
from app.rag.index_documents import (
    delete_invoice_documents,
    index_invoice_documents,
)


def refresh_index(state: HumanAuditState) -> dict:
    """Replace the invoice's existing Qdrant index with updated content."""

    invoice_id = str(state["invoice_id"])
    invoice_data = state["corrected_invoice"]

    lines = [
        f"Invoice ID: {invoice_data.get('invoice_id', invoice_id)}",
        f"Invoice Number: {invoice_data.get('invoice_number', '')}",
        f"Vendor Name: {invoice_data.get('vendor_name', '')}",
        f"Vendor ID: {invoice_data.get('vendor_id', '')}",
        f"PO Number: {invoice_data.get('po_number', '')}",
        f"Invoice Date: {invoice_data.get('invoice_date', '')}",
        f"Currency: {invoice_data.get('currency', '')}",
        f"Subtotal: {invoice_data.get('subtotal', '')}",
        f"Tax Amount: {invoice_data.get('tax_amount', '')}",
        f"Total Amount: {invoice_data.get('total_amount', '')}",
        "",
        "Line Items:",
    ]

    for item in invoice_data.get("line_items", []):
        lines.extend([
            f"Line Number: {item.get('line_number', '')}",
            f"Item Code: {item.get('item_code', '')}",
            f"Description: {item.get('description', '')}",
            f"Quantity: {item.get('quantity', '')}",
            f"Unit Price: {item.get('unit_price', '')}",
            f"Line Total: {item.get('line_total', '')}",
            "",
        ])

    # Convert list of lines into a string for embedding.
    updated_invoice_text = "\n".join(lines)

    report_text = json.dumps(
        state.get("report") or {
            "invoice": invoice_data,
            "discrepancies": state.get("discrepancies", []),
            "missing_fields": state.get("missing_fields", []),
            "validation_status": state.get("validation_status"),
            "recommendation": state.get("recommendation"),
        },
        ensure_ascii=False,
        default=str,
        indent=2,
    )

    original_state = state.get("original_ingestion_state", {})

    # Delete and re-index only this invoice.
    delete_invoice_documents(invoice_id)
    result = index_invoice_documents(
        invoice_id=invoice_id,
        translated_invoice_text=updated_invoice_text,
        report_text=report_text,
        vendor=invoice_data.get("vendor_name"),
        language=original_state.get("source_language", "unknown"),
    )

    return {
        "refresh_index": True,
        "corrected_data": updated_invoice_text,
        "qdrant_refresh_result": result,
    }
