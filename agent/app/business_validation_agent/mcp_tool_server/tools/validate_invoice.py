from __future__ import annotations

import logging
import os
"""Business-validation MCP tool implementation."""

from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests
import yaml

logger = logging.getLogger(__name__)

MOCK_ERP_URL = os.getenv("MOCK_ERP_URL", "http://mock-erp:8000").rstrip("/")
REQUEST_TIMEOUT = float(os.getenv("ERP_REQUEST_TIMEOUT", "10"))
RULES_PATH = Path(
    os.getenv(
        "RULES_PATH",
        str(Path(__file__).resolve().parents[3] / "configs" / "rules.yaml"),
    )
)


def decimal_value(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, str):
            value = value.strip().replace(",", "")
            if not value:
                return None
        result = Decimal(str(value))
        return result if result.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def first_value(data: Any, *keys: str) -> Any:
    if not isinstance(data, dict):
        return None
    for key in keys:
        value = data.get(key)
        if value is not None and value != "":
            return value
    return None


def normalized(value: Any) -> str | None:
    if value is None:
        return None
    return " ".join(str(value).strip().casefold().split())


def load_rules() -> dict:
    if not RULES_PATH.exists():
        logger.warning("Rules file not found at %s; using defaults", RULES_PATH)
        return {}
    with RULES_PATH.open("r", encoding="utf-8") as file:
        return yaml.safe_load(file) or {}


def erp_get(path: str) -> dict | None:
    url = f"{MOCK_ERP_URL}{path}"
    try:
        response = requests.get(url, timeout=REQUEST_TIMEOUT)
        if response.status_code == 404:
            logger.warning("Mock ERP record not found: %s", url)
            return None
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError(f"Expected JSON object from {url}; got {type(payload).__name__}")
        logger.info("Mock ERP request succeeded: %s", url)
        return payload
    except requests.RequestException as exc:
        logger.exception("Mock ERP request failed: %s", url)
        raise RuntimeError(f"Mock ERP request failed for {url}: {exc}") from exc
    except ValueError as exc:
        logger.exception("Invalid Mock ERP response from %s", url)
        raise RuntimeError(f"Invalid JSON response from {url}: {exc}") from exc


def normalize_lines(value: Any) -> list[dict]:
    """Normalize a list of line-item dictionaries and flatten one nested level."""
    if not isinstance(value, list):
        return []
    result: list[dict] = []
    for item in value:
        if isinstance(item, dict):
            result.append(item)
        elif isinstance(item, list):
            result.extend(nested for nested in item if isinstance(nested, dict))
        else:
            logger.warning("Ignoring malformed line item: %r", item)
    return result


def add_issue(
    issues: list,
    field: str,
    invoice_value: Any,
    expected_value: Any,
    message: str,
    severity: str = "high",
    deviation_pct: Decimal | None = None,
) -> None:
    issues.append({
        "field_name": field,
        "invoice_value": str(invoice_value) if invoice_value is not None else None,
        "erp_value": str(expected_value) if expected_value is not None else None,
        "deviation_pct": round(float(deviation_pct), 4) if deviation_pct is not None else None,
        "severity": severity,
        "message": message,
    })


def compare_money(
    issues: list,
    field: str,
    actual_value: Any,
    expected_value: Any,
    tolerance_percent: Any = 0,
    rounding_tolerance: Any = "0.02",
) -> bool:
    actual = decimal_value(actual_value)
    expected = decimal_value(expected_value)

    # Missing invoice values are not discrepancies. The caller records a failed
    # check so the report can show that validation was skipped.
    if actual is None:
        return False
    if expected is None:
        return False

    difference = abs(actual - expected)
    allowed_percent = abs(expected) * Decimal(str(tolerance_percent)) / Decimal("100")
    allowed_difference = max(allowed_percent, Decimal(str(rounding_tolerance)))
    deviation = (
        difference / abs(expected) * Decimal("100")
        if expected != 0
        else (Decimal("0") if actual == 0 else None)
    )
    if difference > allowed_difference:
        add_issue(
            issues, field, actual, expected,
            f"Invoice value {actual} differs from calculated expected value {expected} "
            f"by {difference}; allowed difference is {allowed_difference}.",
            deviation_pct=deviation,
        )
        return False
    return True


def build_result(
    invoice: dict,
    issues: list,
    checks: list,
    missing_fields: list,
    errors: list,
    extra: dict | None = None,
) -> dict:
    # Validation errors have no discrepancy row otherwise, so a manual_review
    # invoice would show nothing to review in the DB/UI.
    for error in errors:
        add_issue(
            issues, "validation_error", None, str(error)[:500],
            f"Validation could not be completed: {error}",
        )

    high = sum(issue["severity"] == "high" for issue in issues)
    medium = sum(issue["severity"] == "medium" for issue in issues)

    # Any discrepancy requires a human decision. Do not automatically reject
    # invoices for price/tax/total mismatches; route them to manual review.
    # Approval is allowed only when validation completed without errors and
    # there are no discrepancies or configured mandatory fields missing.
    if errors or issues or missing_fields:
        status, recommendation = "partial", "manual_review"
    else:
        status, recommendation = "passed", "approve"

    result = {
        "invoice_no": first_value(invoice, "invoice_no", "invoice_number"),
        "po_number": first_value(invoice, "po_number", "purchase_order_number"),
        "status": status,
        "recommendation": recommendation,
        "checks": checks,
        "missing_fields": missing_fields,
        "discrepancies": issues,
        "errors": errors,
        "summary": {
            "total_discrepancies": len(issues),
            "high_severity": high,
            "medium_severity": medium,
        },
    }
    if extra:
        result.update(extra)
    return {
        "validation_result": result,
        "discrepancies": issues,
        "validation_status": status,
        "recommendation": recommendation,
        # Flattened keys help graph/report nodes that read state fields directly.
        "checks": checks,
        "missing_fields": missing_fields,
        "errors": errors,
        **(extra or {}),
    }


def validate_invoice(state: dict) -> dict:
    """Validate only fields actually present on the invoice against Mock ERP."""
    invoice = state.get("invoice_data") or {}
    if not isinstance(invoice, dict):
        invoice = {}

    rules = load_rules()
    tolerances = rules.get("tolerances", {})
    required = rules.get("required_fields", {})
    rounding = tolerances.get("rounding_tolerance", "0.02")
    subtotal_tol = tolerances.get("subtotal_difference_percent", 0)
    price_tol = tolerances.get("price_difference_percent", 5)
    quantity_tol = tolerances.get("quantity_difference_percent", 0)
    tax_tol = tolerances.get("tax_difference_percent", 2)
    total_tol = tolerances.get("total_difference_percent", 0)

    issues: list = []
    checks: list = []
    errors: list = []

    def record_check(name: str, passed: bool, message: str) -> None:
        checks.append({"check": name, "passed": bool(passed), "message": message})

    invoice_no = first_value(invoice, "invoice_no", "invoice_number")
    vendor_name = first_value(invoice, "vendor_name", "supplier_name")
    po_number = first_value(invoice, "po_number", "purchase_order_number")
    currency = first_value(invoice, "currency")
    invoice_subtotal = first_value(invoice, "subtotal", "sub_total")
    invoice_tax = first_value(invoice, "tax_amount", "total_tax", "vat_amount")
    invoice_total = first_value(invoice, "total_amount", "grand_total", "total")
    invoice_lines = normalize_lines(invoice.get("line_items") or [])

    # Required fields missing from the invoice are discrepancies in their own
    # right. Do not look them up in ERP or compare them against ERP values.
    aliases = {
        "invoice_no": invoice_no,
        "invoice_number": invoice_no,
        "invoice_date": first_value(invoice, "invoice_date", "date"),
        "vendor_name": vendor_name,
        "po_number": po_number,
        "currency": currency,
        "subtotal": invoice_subtotal,
        "tax_amount": invoice_tax,
        "total_amount": invoice_total,
    }
    missing_fields: list[str] = []
    missing_issue_fields: set[str] = set()
    for field in required.get("header", []):
        value = aliases.get(field, invoice.get(field))
        if value is None or value == "":
            missing_fields.append(field)
            add_issue(
                issues, field, None, None,
                f"Required invoice field '{field}' is missing from the invoice; ERP lookup/comparison was skipped.",
            )
            missing_issue_fields.add(field)

    line_aliases = {
        "item_code": ("item_code", "sku_code"),
        "description": ("description", "item_description"),
        "qty": ("qty", "quantity"),
        "quantity": ("quantity", "qty"),
        "unit_price": ("unit_price", "price"),
        "line_total": ("line_total", "total", "amount"),
        "total": ("total", "line_total", "amount"),
    }
    required_line_fields = required.get("line_item", [])

    # Only YAML-configured mandatory line fields can create missing-field
    # discrepancies. If line items are absent, report that only when the YAML
    # declares mandatory line-item fields.
    if not invoice_lines and required_line_fields:
        missing_name = "line_items"
        missing_fields.append(missing_name)
        add_issue(
            issues, missing_name, None, None,
            "Required invoice line items are missing; line-item validation was skipped.",
        )

    for index, line in enumerate(invoice_lines, start=1):
        for field in required_line_fields:
            if first_value(line, *line_aliases.get(field, (field,))) is None:
                missing_name = f"line_items[{index}].{field}"
                missing_fields.append(missing_name)
                add_issue(
                    issues, missing_name, None, None,
                    f"Required invoice field '{missing_name}' is missing from the invoice; ERP lookup/comparison was skipped.",
                )

    # Missing fields are discrepancies, but they are not compared with ERP.
    record_check(
        "required_fields",
        not missing_fields,
        "All configured required fields are present."
        if not missing_fields
        else f"Missing required fields: {', '.join(missing_fields)}. Missing fields are not compared against ERP.",
    )

    if not po_number:
        record_check("purchase_order", False, "PO comparison skipped because invoice PO number is missing.")
        return build_result(invoice, issues, checks, missing_fields, errors)

    try:
        po = erp_get(f"/po/{quote(str(po_number), safe='')}")
    except RuntimeError as exc:
        errors.append(str(exc))
        record_check("purchase_order", False, str(exc))
        return build_result(invoice, issues, checks, missing_fields, errors)

    if po is None:
        add_issue(issues, "po_number", po_number, None, f"Purchase order {po_number} was not found in Mock ERP.")
        record_check("purchase_order", False, f"PO {po_number} not found.")
        return build_result(invoice, issues, checks, missing_fields, errors)
    record_check("purchase_order", True, f"Found PO {po_number}.")

    po_vendor = po.get("vendor") if isinstance(po.get("vendor"), dict) else {}

    # Verify vendor only if the invoice actually has a vendor name.
    if vendor_name:
        try:
            vendor = erp_get(f"/vendor/{quote(str(vendor_name), safe='')}")
        except RuntimeError as exc:
            errors.append(str(exc))
            vendor = None

        if vendor is None:
            add_issue(issues, "vendor_name", vendor_name, po_vendor.get("vendor_name"),
                      f"Vendor '{vendor_name}' was not found by the Mock ERP vendor endpoint.")
            record_check("vendor_name", False, "Vendor lookup failed.")
        else:
            erp_vendor_name = vendor.get("vendor_name")
            vendor_ok = normalized(vendor_name) == normalized(erp_vendor_name)
            po_vendor_ok = (
                not po_vendor.get("vendor_name")
                or normalized(erp_vendor_name) == normalized(po_vendor.get("vendor_name"))
            )
            if not vendor_ok:
                add_issue(issues, "vendor_name", vendor_name, erp_vendor_name,
                          f"Invoice vendor '{vendor_name}' does not match vendor master '{erp_vendor_name}'.")
            if not po_vendor_ok:
                add_issue(issues, "po_vendor_name", erp_vendor_name, po_vendor.get("vendor_name"),
                          "Vendor record does not match the vendor associated with the PO.")
            record_check("vendor_name", vendor_ok and po_vendor_ok, "Invoice vendor checked against vendor master and PO.")
            invoice_vendor_id = first_value(invoice, "vendor_id", "supplier_id")
            erp_vendor_id = vendor.get("vendor_id")
            if invoice_vendor_id and erp_vendor_id and normalized(invoice_vendor_id) != normalized(erp_vendor_id):
                add_issue(issues, "vendor_id", invoice_vendor_id, erp_vendor_id,
                          "Invoice vendor ID differs from the vendor master ID.")
    else:
        record_check("vendor_name", True, "Vendor comparison skipped because invoice vendor name is absent.")

    po_lines = normalize_lines(po.get("line_items") or [])
    logger.info("Loaded %d valid PO line items for %s", len(po_lines), po_number)

    # Compare currency only when the invoice has a currency value.
    if currency:
        currencies = {
            normalized(line.get("currency"))
            for line in po_lines
            if line.get("currency")
        }
        if len(currencies) > 1:
            add_issue(issues, "currency", currency, ", ".join(sorted(currencies)),
                      "PO has multiple line-item currencies; cannot determine one expected currency.")
            record_check("currency", False, "PO contains multiple currencies.")
        else:
            expected_currency = next(iter(currencies), normalized(po_vendor.get("currency")))
            if expected_currency is None:
                record_check("currency", True, "Currency comparison skipped because ERP currency is absent.")
            else:
                currency_ok = normalized(currency) == expected_currency
                if not currency_ok:
                    add_issue(issues, "currency", currency, expected_currency,
                              f"Invoice currency '{currency}' differs from PO/vendor currency '{expected_currency}'.")
                record_check("currency", currency_ok, "Invoice currency compared with PO/vendor currency.")
    else:
        record_check("currency", True, "Currency comparison skipped because invoice currency is absent.")

    po_lines_by_code: dict[str, list[dict]] = {}
    for po_line in po_lines:
        code = normalized(first_value(po_line, "item_code", "sku_code"))
        if code:
            po_lines_by_code.setdefault(code, []).append(po_line)

    matched_codes: set[str] = set()
    invoice_codes_present: set[str] = set()
    all_invoice_lines_have_codes = bool(invoice_lines) and all(
        bool(first_value(line, "item_code", "sku_code")) for line in invoice_lines
    )
    for index, line in enumerate(invoice_lines, start=1):
        prefix = f"line_items[{index}]"
        code = first_value(line, "item_code", "sku_code")
        qty = first_value(line, "qty", "quantity")
        unit_price = first_value(line, "unit_price", "price")
        line_total = first_value(line, "line_total", "total", "amount")

        # If item_code is absent, don't attempt item lookup or infer that the PO
        # item is missing. Other present fields can still be validated only when
        # a reliable PO line match exists, which requires an item code.
        if not code:
            record_check(f"{prefix}.item_code", True, "Item matching skipped because invoice item code is absent.")
            continue

        normalized_code = normalized(code)
        invoice_codes_present.add(normalized_code)
        candidates = po_lines_by_code.get(normalized_code, [])
        if not candidates:
            add_issue(issues, f"{prefix}.item_code", code, None,
                      f"Invoice item code '{code}' is not present in PO {po_number}.")
            record_check(f"{prefix}.item_code", False, "Invoice item code not found in PO.")
            continue
        if len(candidates) > 1:
            add_issue(issues, f"{prefix}.item_code", code, None,
                      f"Item code '{code}' appears multiple times in the PO; matching is ambiguous.")
            record_check(f"{prefix}.item_code", False, "Duplicate item code in PO.")
            continue

        po_line = candidates[0]
        matched_codes.add(normalized_code)

        # Only compare a line field when that invoice field was actually extracted.
        if qty is not None:
            qty_ok = compare_money(
                issues, f"{prefix}.quantity", qty,
                first_value(po_line, "qty", "quantity"), quantity_tol, "0",
            )
            record_check(f"{prefix}.quantity", qty_ok, "Invoice quantity compared with PO quantity.")
        else:
            record_check(f"{prefix}.quantity", True, "Quantity comparison skipped because invoice quantity is absent.")

        if unit_price is not None:
            price_ok = compare_money(
                issues, f"{prefix}.unit_price", unit_price,
                first_value(po_line, "unit_price", "price"), price_tol, rounding,
            )
            record_check(f"{prefix}.unit_price", price_ok, "Invoice unit price compared with PO unit price.")
        else:
            record_check(f"{prefix}.unit_price", True, "Unit-price comparison skipped because invoice unit price is absent.")

        if qty is not None and unit_price is not None and line_total is not None:
            q = decimal_value(qty)
            price = decimal_value(unit_price)
            actual_line_total = decimal_value(line_total)
            if q is not None and price is not None and actual_line_total is not None:
                expected_line_total = q * price
                line_ok = abs(actual_line_total - expected_line_total) <= Decimal(str(rounding))
                if not line_ok:
                    add_issue(
                        issues, f"{prefix}.line_total", actual_line_total, expected_line_total,
                        f"Invoice line total {actual_line_total} does not equal quantity × unit price ({expected_line_total}).",
                    )
                record_check(f"{prefix}.line_total", line_ok, "Invoice line arithmetic checked.")
        else:
            record_check(f"{prefix}.line_total", True, "Line-total arithmetic skipped because one or more invoice values are absent.")

    # Check PO line coverage only when every extracted invoice line has an item
    # code. If a code is missing, that missing invoice field is already a
    # discrepancy; do not infer that the corresponding ERP item is absent.
    if all_invoice_lines_have_codes:
        for code in po_lines_by_code:
            if code not in invoice_codes_present:
                add_issue(issues, "missing_po_item", None, code,
                          f"PO item '{code}' is not represented by any coded invoice line.")
    else:
        record_check(
            "po_line_coverage", True,
            "PO line coverage comparison skipped because one or more invoice item codes are missing.",
        )

    # Calculate subtotal from PO line items. Header total_amount is diagnostic only;
    # it is not treated as a source of tax or grand total.
    po_line_subtotal = Decimal("0")
    subtotal_complete = bool(po_lines)
    for po_line in po_lines:
        qty = decimal_value(first_value(po_line, "qty", "quantity"))
        price = decimal_value(first_value(po_line, "unit_price", "price"))
        if qty is None or price is None:
            subtotal_complete = False
            continue
        po_line_subtotal += qty * price
    po_line_subtotal = po_line_subtotal.quantize(Decimal("0.01"))
    po_header_total = decimal_value(po.get("total_amount"))

    if subtotal_complete:
        if po_header_total is not None:
            header_ok = abs(po_header_total - po_line_subtotal) <= Decimal(str(rounding))
            record_check(
                "po_header_total_vs_lines", header_ok,
                f"ERP header total_amount={po_header_total}; calculated PO line subtotal={po_line_subtotal}. "
                "This is an ERP data-quality check, not an invoice discrepancy.",
            )
        else:
            record_check("po_header_total_vs_lines", True, "ERP header total absent; line subtotal calculated from PO items.")

        if invoice_subtotal is not None:
            subtotal_ok = compare_money(
                issues, "subtotal", invoice_subtotal, po_line_subtotal, subtotal_tol, rounding,
            )
            record_check("subtotal", subtotal_ok, f"Invoice subtotal compared with PO line subtotal {po_line_subtotal}.")
        else:
            record_check("subtotal", True, "Subtotal comparison skipped because invoice subtotal is absent.")
        expected_subtotal = po_line_subtotal
    else:
        expected_subtotal = None
        record_check("subtotal", True, "Subtotal comparison skipped because PO line quantities/prices are incomplete.")

    # Calculate GST from PO quantities/prices and each SKU's GST rate.
    expected_tax = Decimal("0")
    tax_complete = bool(po_lines)
    tax_breakdown = []
    for po_line in po_lines:
        item_code = first_value(po_line, "item_code", "sku_code")
        qty = decimal_value(first_value(po_line, "qty", "quantity"))
        price = decimal_value(first_value(po_line, "unit_price", "price"))
        sku = po_line.get("sku") if isinstance(po_line.get("sku"), dict) else {}
        gst_value = first_value(po_line, "gst_rate")
        if gst_value is None:
            gst_value = first_value(sku, "gst_rate")
        if gst_value is None and item_code:
            try:
                sku_response = erp_get(f"/sku/{quote(str(item_code), safe='')}")
                if sku_response:
                    gst_value = first_value(sku_response, "gst_rate")
            except RuntimeError as exc:
                errors.append(str(exc))

        gst_rate = decimal_value(gst_value)
        if qty is None or price is None or gst_rate is None:
            tax_complete = False
            record_check(
                f"gst.{item_code or 'unknown'}", False,
                "GST calculation skipped/incomplete because ERP quantity, unit price, or SKU GST rate is unavailable.",
            )
            continue

        taxable = qty * price
        line_tax = (taxable * gst_rate / Decimal("100")).quantize(Decimal("0.01"))
        expected_tax += line_tax
        tax_breakdown.append({
            "item_code": item_code,
            "taxable_amount": str(taxable.quantize(Decimal("0.01"))),
            "gst_rate": str(gst_rate),
            "expected_tax": str(line_tax),
        })

    expected_tax = expected_tax.quantize(Decimal("0.01"))
    expected_grand_total = None

    if tax_complete and po_lines:
        # Only emit a tax discrepancy when invoice tax exists and is different.
        if invoice_tax is not None:
            tax_ok = compare_money(issues, "tax_amount", invoice_tax, expected_tax, tax_tol, rounding)
            record_check("tax_amount", tax_ok, f"Invoice tax compared with calculated GST {expected_tax}.")
        else:
            record_check("tax_amount", True, f"Tax comparison skipped because invoice tax is absent; calculated GST is {expected_tax}.")

        if expected_subtotal is not None:
            expected_grand_total = (expected_subtotal + expected_tax).quantize(Decimal("0.01"))
            if invoice_total is not None:
                total_ok = compare_money(
                    issues, "total_amount", invoice_total, expected_grand_total, total_tol, rounding,
                )
                record_check("total_amount", total_ok, f"Invoice total compared with calculated subtotal + GST ({expected_grand_total}).")
            else:
                record_check("total_amount", True, f"Total comparison skipped because invoice total is absent; calculated total is {expected_grand_total}.")
    else:
        record_check("tax_amount", True, "Tax comparison skipped because expected GST could not be calculated from ERP data.")

    return build_result(
        invoice, issues, checks, missing_fields, errors,
        extra={
            "MOCK_ERP_URL": MOCK_ERP_URL,
            "po_subtotal_from_lines": str(po_line_subtotal) if subtotal_complete else None,
            "po_header_total_amount": str(po_header_total) if po_header_total is not None else None,
            "expected_tax": str(expected_tax) if tax_complete and po_lines else None,
            "expected_grand_total": str(expected_grand_total) if expected_grand_total is not None else None,
            "tax_breakdown": tax_breakdown,
        },
    )


