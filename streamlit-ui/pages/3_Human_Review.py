import pandas as pd
import streamlit as st

from decimal import Decimal, InvalidOperation

from service import (
    fetch_discrepancy_invoice_ids,
    get_invoice_details,
    submit_corrections,
)




st.set_page_config(
    page_title="Human Review",
    page_icon="📝",
    layout="wide",
)

st.title("Human Review")

st.write(
    "Review invoice information, correct extracted values, "
    "and optionally revalidate the invoice against the ERP."
)



if "human_review_form_version" not in st.session_state:
    st.session_state["human_review_form_version"] = 0

if "human_review_selected_id" not in st.session_state:
    st.session_state["human_review_selected_id"] = None

if "human_review_refresh_token" not in st.session_state:
    st.session_state["human_review_refresh_token"] = 0

if "human_review_success_message" not in st.session_state:
    st.session_state["human_review_success_message"] = None


form_version = st.session_state["human_review_form_version"]


def text_value(value):
    """Convert a value into a string suitable for a widget."""

    if value is None:
        return ""

    return str(value)


def normalize_text(value):
    """Normalize text values for comparison."""

    if value is None:
        return None

    value = str(value).strip()

    return value if value else None


def normalize_decimal(value):
    """Normalize numeric values for comparison."""

    if value is None or str(value).strip() == "":
        return None

    try:
        return Decimal(str(value).strip()).normalize()

    except (InvalidOperation, ValueError):
        raise ValueError(
            f"'{value}' is not a valid numeric value."
        )


def has_changed(field, old_value, new_value, numeric_fields):
    """Determine whether a field has actually changed."""

    if field in numeric_fields:
        return (
            normalize_decimal(old_value)
            != normalize_decimal(new_value)
        )

    return normalize_text(old_value) != normalize_text(new_value)


def validate_numeric_fields(values, numeric_fields):
    """Validate numeric fields before submitting."""

    for field in numeric_fields:
        if field in values and values[field] not in (None, ""):
            normalize_decimal(values[field])


def get_latest_invoice(invoice_id):
    """
    Fetch invoice details from FastAPI.

    The backend currently returns:
        {"invoice_data": {...}}

    This function also supports a direct invoice dictionary.
    """

    response = get_invoice_details(invoice_id)

    if not isinstance(response, dict):
        raise ValueError(
            "The backend returned an unexpected invoice response."
        )

    if "invoice_data" in response:
        invoice = response["invoice_data"]
    else:
        invoice = response

    if not isinstance(invoice, dict) or not invoice:
        raise ValueError(
            f"No invoice details were found for {invoice_id}."
        )

    return invoice


def get_dataframe_records(dataframe):
    """Convert an editable DataFrame into dictionaries."""

    return dataframe.to_dict(orient="records")


def prepare_line_item_records(line_items):
    """
    Prepare line items for st.data_editor.

    The backend response uses line_item_id as the primary
    identifier, so preserve it when sending corrections.
    """

    prepared = []

    for item in line_items:
        item = dict(item)

        prepared.append({
            "line_item_id": item.get(
                "line_item_id",
                item.get("id"),
            ),
            "line_number": item.get(
                "line_number",
                item.get("line_number"),
            ),
            "item_code": item.get("item_code"),
            "description": item.get("description"),
            "quantity": item.get("quantity"),
            "unit_price": item.get("unit_price"),
            "line_total": item.get("line_total"),
        })

    return prepared


def build_line_item_changes(original_items, edited_items):
    """
    Build a payload containing only changed line-item fields.

    The line item ID is retained separately and is not
    submitted as an editable field.
    """

    editable_line_fields = {
        "line_number",
        "item_code",
        "description",
        "quantity",
        "unit_price",
        "line_total",
    }

    numeric_line_fields = {
        "line_number",
        "quantity",
        "unit_price",
        "line_total",
    }

    original_by_id = {
        str(item.get("line_item_id")): item
        for item in original_items
    }

    corrections = []

    for edited_item in edited_items:
        line_item_id = edited_item.get("line_item_id")

        if line_item_id is None:
            continue

        original_item = original_by_id.get(str(line_item_id))

        if original_item is None:
            continue

        changes = {}

        for field in editable_line_fields:
            old_value = original_item.get(field)
            new_value = edited_item.get(field)

            if has_changed(
                field,
                old_value,
                new_value,
                numeric_line_fields,
            ):
                changes[field] = new_value

        if changes:
            validate_numeric_fields(
                changes,
                numeric_line_fields,
            )

            corrections.append({
                "line_item_id": int(line_item_id),
                "changes": changes,
            })

    return corrections


def format_status(value):
    if not value:
        return "Unknown"

    return str(value).replace("_", " ").upper()



try:
    invoice_ids = fetch_discrepancy_invoice_ids()

except Exception as exc:
    st.error(f"Unable to fetch invoice IDs: {exc}")
    st.stop()


if isinstance(invoice_ids, dict):
    invoice_ids = invoice_ids.get("invoice_ids", [])


if not invoice_ids:
    st.info("No invoices are currently available for human review.")
    st.stop()


invoice_ids = [str(invoice_id) for invoice_id in invoice_ids]


previous_invoice_id = st.session_state.get(
    "human_review_selected_id"
)

if previous_invoice_id in invoice_ids:
    default_index = invoice_ids.index(previous_invoice_id)
else:
    default_index = 0


selected_invoice_id = st.selectbox(
    "Select Invoice",
    options=invoice_ids,
    index=default_index,
    key="human_review_invoice_selector",
)


if selected_invoice_id != previous_invoice_id:

    st.session_state["human_review_selected_id"] = (
        selected_invoice_id
    )

    st.session_state["human_review_form_version"] += 1

    st.session_state["human_review_success_message"] = None

    st.rerun()



try:
    invoice = get_latest_invoice(selected_invoice_id)

except Exception as exc:
    st.error(f"Unable to fetch invoice details: {exc}")
    st.stop()


line_items = invoice.get("line_items") or []
discrepancies = invoice.get("discrepancies") or []
human_feedback = invoice.get("human_feedback") or []


original_header = {
    "invoice_number": invoice.get("invoice_number"),
    "vendor_name": invoice.get("vendor_name"),
    "po_number": invoice.get("po_number"),
    "invoice_date": invoice.get("invoice_date"),
    "currency": invoice.get("currency"),
    "subtotal": invoice.get("subtotal"),
    "tax_amount": invoice.get("tax_amount"),
    "total_amount": invoice.get("total_amount"),
}



success_message = st.session_state.get(
    "human_review_success_message"
)

if success_message:
    st.success(success_message)

    st.session_state["human_review_success_message"] = None



st.divider()

st.header("1. Invoice Summary")

col1, col2, col3, col4 = st.columns(4)

col1.metric(
    "Invoice Number",
    text_value(invoice.get("invoice_number")) or "Missing",
)

col2.metric(
    "Vendor",
    text_value(invoice.get("vendor_name")) or "Unknown",
)

col3.metric(
    "Validation Status",
    format_status(invoice.get("validation_status")),
)

col4.metric(
    "Current Discrepancies",
    len(discrepancies),
)



st.divider()

st.header("2. Invoice Header")

st.caption(
    "Edit only the fields that need correction. "
    "Unchanged fields will not be included in the request."
)


editable_fields = [
    "invoice_number",
    "vendor_name",
    "po_number",
    "invoice_date",
    "currency",
    "subtotal",
    "tax_amount",
    "total_amount",
]

numeric_fields = {
    "subtotal",
    "tax_amount",
    "total_amount",
}

field_labels = {
    "invoice_number": "Invoice Number",
    "vendor_name": "Vendor Name",
    "po_number": "Purchase Order Number",
    "invoice_date": "Invoice Date",
    "currency": "Currency",
    "subtotal": "Subtotal",
    "tax_amount": "Tax Amount",
    "total_amount": "Total Amount",
}


edited_header = {}

col1, col2 = st.columns(2)

for index, field in enumerate(editable_fields):

    target_col = col1 if index % 2 == 0 else col2

    with target_col:
        edited_header[field] = st.text_input(
            field_labels[field],
            value=text_value(original_header.get(field)),
            key=(
                f"header_{selected_invoice_id}_"
                f"{form_version}_{field}"
            ),
        )



st.divider()

st.header("3. Line Items")

original_line_items = prepare_line_item_records(line_items)

if original_line_items:

    original_line_df = pd.DataFrame(original_line_items)

    edited_line_df = st.data_editor(
        original_line_df,
        key=(
            f"line_items_{selected_invoice_id}_"
            f"{form_version}"
        ),
        use_container_width=True,
        hide_index=True,
        num_rows="fixed",
        disabled=["line_item_id"],
        column_config={
            "line_item_id": st.column_config.TextColumn(
                "Line Item ID",
                disabled=True,
            ),
            "line_number": st.column_config.NumberColumn(
                "Line Number",
                step=1,
            ),
            "item_code": st.column_config.TextColumn(
                "Item Code",
            ),
            "description": st.column_config.TextColumn(
                "Description",
                width="large",
            ),
            "quantity": st.column_config.NumberColumn(
                "Quantity",
                format="%.3f",
            ),
            "unit_price": st.column_config.NumberColumn(
                "Unit Price",
                format="%.2f",
            ),
            "line_total": st.column_config.NumberColumn(
                "Line Total",
                format="%.2f",
            ),
        },
    )

    edited_line_items = get_dataframe_records(edited_line_df)

else:
    st.info("No line items are available for this invoice.")

    edited_line_items = []


st.divider()

st.header("4. Discrepancies")

st.caption(
    "These results are read-only. They should reflect the "
    "latest persisted validation results from the backend."
)


if discrepancies:

    discrepancy_df = pd.DataFrame(discrepancies)

    st.dataframe(
        discrepancy_df,
        use_container_width=True,
        hide_index=True,
    )

else:
    st.success(
        "No discrepancy records were returned for this invoice."
    )



st.divider()

st.header("5. Previous Human Feedback")

if human_feedback:

    feedback_df = pd.DataFrame(human_feedback)

    st.dataframe(
        feedback_df,
        use_container_width=True,
        hide_index=True,
    )

else:
    st.info(
        "No previous human corrections have been recorded."
    )



st.divider()

st.subheader("Review Submission")

reviewer = st.text_input(
    "Reviewed By",
    key=f"reviewer_{selected_invoice_id}_{form_version}",
    placeholder="Enter reviewer name",
)

revalidate = st.checkbox(
    "Revalidate against ERP",
    value=False,
    key=f"revalidate_{selected_invoice_id}_{form_version}",
)



header_changes = {}

for field, new_value in edited_header.items():

    old_value = original_header.get(field)

    if has_changed(
        field,
        old_value,
        new_value,
        numeric_fields,
    ):
        header_changes[field] = new_value



try:
    line_item_changes = build_line_item_changes(
        original_line_items,
        edited_line_items,
    )

except ValueError as exc:
    st.error(f"Invalid line-item value: {exc}")
    line_item_changes = None


has_edits = bool(header_changes) or bool(line_item_changes)

if line_item_changes is None:
    has_edits = False


st.caption(
    "The submit button is enabled only when at least one "
    "invoice field or line item has changed."
)


if st.button(
    "Submit Corrections",
    type="primary",
    use_container_width=True,
    disabled=not has_edits,
    key=f"submit_{selected_invoice_id}_{form_version}",
):

    if not reviewer.strip():

        st.error("Please enter the reviewer name.")

    else:

        try:
            validate_numeric_fields(
                header_changes,
                numeric_fields,
            )

            payload = {
                "corrections": {
                    "invoice_fields": header_changes,
                    "line_items": line_item_changes,
                },
                "corrected_by": reviewer.strip(),
                "revalidate": revalidate,
            }

            with st.spinner(
                "Saving corrections"
                + (
                    " and revalidating against ERP..."
                    if revalidate
                    else "..."
                )
            ):

                result = submit_corrections(
                    selected_invoice_id,
                    payload,
                )

            if not isinstance(result, dict):
                raise ValueError(
                    "The backend returned an unexpected response."
                )

            st.session_state["human_review_form_version"] += 1

            st.session_state["human_review_refresh_token"] += 1

            if revalidate:
                st.session_state[
                    "human_review_success_message"
                ] = (
                    "Corrections submitted. The page is refreshing "
                    "to load the latest invoice and validation results."
                )
            else:
                st.session_state[
                    "human_review_success_message"
                ] = (
                    "Corrections saved successfully. "
                    "The latest invoice details are being loaded."
                )

            st.rerun()

        except ValueError as exc:
            st.error(f"Invalid input: {exc}")

        except Exception as exc:
            st.error(f"Unable to submit corrections: {exc}")
          