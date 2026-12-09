"""Reporting MCP tool implementation for JSON and HTML output."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import html
import json
import os
import re


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _first(data: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        value = data.get(key)
        if value is not None and value != "":
            return value
    return default


def _display(value: Any, missing_text: str = "Not available") -> str:
    if value is None or value == "":
        return missing_text
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def _reason(discrepancy: dict[str, Any]) -> str:
    """Support both old and new validate.py discrepancy key names."""
    message = _first(discrepancy, "reason", "message", "description")
    field = _first(discrepancy, "field_name", "field", default="Unknown field")
    invoice_value = _first(discrepancy, "invoice_value", "actual_value")
    expected_value = _first(
        discrepancy, "expected_value", "erp_value", "expected", "expected_amount"
    )

    if message:
        reason = str(message)
    elif invoice_value is None:
        reason = f"The invoice value for '{field}' was not extracted or was not supplied to validation."
    elif expected_value is None:
        reason = f"No expected value was available from the ERP or validation rules for '{field}'."
    else:
        reason = f"The invoice value for '{field}' does not match the expected value."

    # Make missing-value cases explicit even if validate.py supplied a generic message.
    if invoice_value is None and not re.search(r"\b(missing|none|null|not extracted|not supplied)\b", reason, re.I):
        reason += " The invoice value is missing (None), so this field could not be verified."
    if expected_value is None and not re.search(r"\b(expected|erp|missing|unavailable|could not|cannot|unable)\b", reason, re.I):
        reason += " The expected value is unavailable."
    return reason


def _normalize_discrepancies(items: list[Any]) -> list[dict[str, Any]]:
    """Normalize validator output keys and remove exact/semantic duplicates."""
    normalized: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str]] = set()

    for item in items:
        if not isinstance(item, dict):
            normalized.append({
                "field_name": "unknown",
                "invoice_value": _display(item),
                "expected_value": "Not available",
                "reason": "Malformed discrepancy entry returned by validation.",
                "severity": "high",
            })
            continue

        field = str(_first(item, "field_name", "field", default="unknown"))
        invoice_value = _first(item, "invoice_value", "actual_value")
        expected_value = _first(
            item, "expected_value", "erp_value", "expected", "expected_amount"
        )
        reason = _reason(item)
        severity = str(_first(item, "severity", default="high"))

        normalized_item = {
            "field_name": field,
            "invoice_value": invoice_value,
            "expected_value": expected_value,
            "reason": reason,
            "severity": severity,
        }
        if item.get("deviation_pct") is not None:
            normalized_item["deviation_pct"] = item["deviation_pct"]

        # De-duplicate entries that describe the same field/value/reason.
        key = (
            field.casefold(),
            _display(invoice_value, "None").strip().casefold(),
            _display(expected_value, "None").strip().casefold(),
            reason.strip().casefold(),
        )
        if key in seen:
            continue
        seen.add(key)
        normalized.append(normalized_item)

    return normalized


def generate_report(state: dict[str, Any]) -> dict[str, Any]:
    """Generate JSON and HTML reports from the LangGraph state."""
    state = _as_dict(state)
    data = _as_dict(state.get("invoice_data"))

    # Validation output may be merged into state, or retained under validation_result.
    validation_wrapper = _as_dict(state.get("validation_result"))
    validation = _as_dict(validation_wrapper.get("validation_result")) or validation_wrapper

    raw_discrepancies = state.get("discrepancies")
    if not isinstance(raw_discrepancies, list):
        raw_discrepancies = validation.get("discrepancies", [])
    discrepancies = _normalize_discrepancies(_as_list(raw_discrepancies))

    missing_fields = state.get("missing_fields")
    if not isinstance(missing_fields, list):
        missing_fields = validation.get("missing_fields", [])
    missing_fields = [str(item) for item in _as_list(missing_fields)]

    validation_status = _first(
        state, "validation_status", default=_first(validation, "status", default="partial")
    )
    recommendation = _first(
        state, "recommendation", default=_first(validation, "recommendation", default="manual_review")
    )

    report = {
        "file_path": state.get("file_path"),
        "file_checksum": state.get("file_checksum"),
        "metadata_path": state.get("metadata_path"),
        "invoice": data,
        "source_language": state.get("source_language", "unknown"),
        "was_translated": state.get("was_translated", False),
        "translation_confidence": state.get("translation_confidence", 0.0),
        "extraction_method": state.get("extraction_method"),
        "missing_fields": missing_fields,
        "metadata_conflicts": _as_list(state.get("metadata_conflicts")),
        "discrepancies": discrepancies,
        "validation_status": validation_status,
        "recommendation": recommendation,
        "validation_checks": _as_list(state.get("checks", validation.get("checks", []))),
        "validation_errors": _as_list(state.get("errors", validation.get("errors", []))),
        "expected_tax": _first(state, "expected_tax", default=validation.get("expected_tax")),
        "expected_grand_total": _first(
            state, "expected_grand_total", default=validation.get("expected_grand_total")
        ),
        "po_subtotal_from_lines": _first(
            state, "po_subtotal_from_lines", default=validation.get("po_subtotal_from_lines")
        ),
        "processed_at": datetime.now(timezone.utc).isoformat(),
    }

    # In Docker, /app/data is a bind mount, so reports survive container
    # destruction. The fallback resolves to <repository>/data/reports for
    # local development.
    default_output_dir = (
        Path(__file__).resolve().parents[4] / "data" / "reports"
    )
    out_dir = Path(
        os.getenv("REPORT_OUTPUT_DIR", str(default_output_dir))
    ).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    file_path = state.get("file_path")
    base = Path(str(file_path)).stem if file_path else "invoice"
    if state.get("report_revision"):
        base = f"{base}.{state['report_revision']}"
    # Avoid path traversal or invalid filename characters from incoming file names.
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._") or "invoice"
    json_path = out_dir / f"{base}.report.json"
    html_path = out_dir / f"{base}.report.html"

    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )

    def cell(value: Any, missing_text: str = "Not available") -> str:
        return html.escape(_display(value, missing_text))

    rows = []
    for discrepancy in discrepancies:
        rows.append(
            "<tr>"
            f"<td>{cell(discrepancy.get('field_name'))}</td>"
            f"<td>{cell(discrepancy.get('invoice_value'), 'Missing (None)')}</td>"
            f"<td>{cell(discrepancy.get('expected_value'), 'Not available from ERP')}</td>"
            f"<td>{cell(discrepancy.get('reason'))}</td>"
            f"<td>{cell(discrepancy.get('severity', 'high'))}</td>"
            "</tr>"
        )
    discrepancy_rows = "".join(rows) or (
        '<tr><td colspan="5">No discrepancies found.</td></tr>'
    )

    missing_text = ", ".join(missing_fields) if missing_fields else "None"
    invoice_number = _first(data, "invoice_no", "invoice_number", default=base)
    vendor_name = _first(data, "vendor_name", "supplier_name", default="Unknown")
    confidence = report["translation_confidence"]
    try:
        confidence_display = f"{float(confidence):.2f}"
    except (TypeError, ValueError):
        confidence_display = cell(confidence)

    check_rows = []
    for check in report["validation_checks"]:
        if not isinstance(check, dict):
            continue
        passed = bool(check.get("passed"))
        status_label = "PASS" if passed else "FAIL"
        check_rows.append(
            "<tr>"
            f"<td>{cell(check.get('check', 'Unnamed check'))}</td>"
            f"<td>{status_label}</td>"
            f"<td>{cell(check.get('message', 'No diagnostic message provided'))}</td>"
            "</tr>"
        )
    checks_html = (
        "<h2>Validation checks</h2><table><thead><tr>"
        "<th>Check</th><th>Result</th><th>Details</th></tr></thead><tbody>"
        + ("".join(check_rows) or '<tr><td colspan="3">No check details available.</td></tr>')
        + "</tbody></table>"
    )

    errors_html = ""
    if report["validation_errors"]:
        errors_html = (
            "<h2>Validation errors</h2><ul>"
            + "".join(f"<li>{cell(error)}</li>" for error in report["validation_errors"])
            + "</ul>"
        )

    html_doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Invoice Audit Report</title>
<style>
body {{ font: 15px Arial, sans-serif; margin: 2rem; color: #222; }}
h1, h2 {{ color: #17324d; }}
.summary {{ display: grid; grid-template-columns: repeat(auto-fit,minmax(180px,1fr)); gap: .75rem; }}
.summary div {{ border: 1px solid #ddd; border-radius: 6px; padding: .8rem; }}
table {{ border-collapse: collapse; width: 100%; margin: 1rem 0 2rem; }}
td, th {{ border: 1px solid #bbb; padding: .65rem; text-align: left; vertical-align: top; overflow-wrap: anywhere; }}
th {{ background: #eee; }}
.status {{ font-weight: bold; }}
.note {{ color: #555; }}
</style>
</head>
<body>
<h1>Invoice Audit Report</h1>
<div class="summary">
<div><b>Invoice</b><p>{cell(invoice_number)}</p></div>
<div><b>Vendor</b><p>{cell(vendor_name)}</p></div>
<div><b>Status</b><p class="status">{cell(validation_status)}</p></div>
<div><b>Recommendation</b><p class="status">{cell(recommendation)}</p></div>
</div>
<p><b>Missing fields:</b> {cell(missing_text)}</p>
<p><b>Source language:</b> {cell(report['source_language'])};
<b>Translated:</b> {cell(report['was_translated'])};
<b>Translation confidence:</b> {confidence_display}</p>
<p><b>Expected PO line subtotal:</b> {cell(report['po_subtotal_from_lines'])}</p>
<p><b>Expected tax:</b> {cell(report['expected_tax'])}</p>
<p><b>Expected grand total:</b> {cell(report['expected_grand_total'])}</p>
<h2>Discrepancies ({len(discrepancies)})</h2>
<p class="note">“Missing (None)” means the invoice value was not available to the validator. “Not available from ERP” means the validator did not have an expected value to compare.</p>
<table><thead><tr><th>Field</th><th>Invoice value</th><th>Expected value</th><th>Reason / details</th><th>Severity</th></tr></thead>
<tbody>{discrepancy_rows}</tbody></table>
{checks_html}
{errors_html}
<p class="note">Processed at: {cell(report['processed_at'])}</p>
</body></html>"""

    html_path.write_text(html_doc, encoding="utf-8")
    logger = __import__("logging").getLogger(__name__)
    logger.info("Wrote invoice audit reports: %s and %s", json_path, html_path)

    return {
        "report": report,
        "report_json_path": str(json_path),
        "report_html_path": str(html_path),
    }
