from __future__ import annotations

from copy import deepcopy
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any


NUMERIC_FIELDS = {
    "subtotal", "tax_amount", "total_amount",
    "quantity", "unit_price", "line_total",
}
HEADER_FIELDS = {
    "invoice_number", "invoice_no", "vendor_name", "po_number",
    "invoice_date", "currency", "subtotal", "tax_amount",
    "total_amount", "vendor_id",
}
LINE_FIELDS = {"item_code", "description", "quantity", "unit_price", "line_total"}


def _convert(field: str, value: Any) -> Any:
    if value is None:
        return None
    if field in NUMERIC_FIELDS:
        try:
            return Decimal(str(value).replace(",", "").strip())
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(f"Invalid numeric value for {field}: {value}") from exc
    if field == "invoice_date":
        if isinstance(value, date):
            return value.isoformat()
        return date.fromisoformat(str(value)[:10]).isoformat()
    return value


def apply_corrections_node(state: dict[str, Any]) -> dict[str, Any]:
    original = state.get("original_invoice")
    corrections = state.get("corrections", {})
    if not isinstance(original, dict):
        raise ValueError("original_invoice is missing")
    if not isinstance(corrections, dict):
        raise TypeError("corrections must be a dictionary")

    header_changes = corrections.get("invoice_fields", {})
    line_changes = corrections.get("line_items", [])
    if not isinstance(header_changes, dict) or not isinstance(line_changes, list):
        raise TypeError("Invalid corrections structure")

    corrected = deepcopy(original)

    for field, value in header_changes.items():
        if field not in HEADER_FIELDS:
            raise ValueError(f"Unsupported invoice field: {field}")
        target = "invoice_number" if field == "invoice_no" else field
        corrected[target] = _convert(target, value)

    by_id = {
        int(line["line_item_id"]): line
        for line in corrected.get("line_items", [])
    }
    seen: set[int] = set()

    for entry in line_changes:
        line_id = int(entry["line_item_id"])
        if line_id in seen:
            raise ValueError(f"Duplicate line_item_id: {line_id}")
        seen.add(line_id)
        changes = entry.get("changes", {})
        if not isinstance(changes, dict) or not changes:
            raise ValueError(f"No changes supplied for line item {line_id}")
        line = by_id.get(line_id)
        if line is None:
            raise ValueError(f"Line item {line_id} does not belong to this invoice")
        for field, value in changes.items():
            if field not in LINE_FIELDS:
                raise ValueError(f"Unsupported line-item field: {field}")
            line[field] = _convert(field, value)

    return {"corrected_invoice": corrected}
