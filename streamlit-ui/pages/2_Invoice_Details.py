import streamlit as st
import requests
import pandas as pd
import html

from service import get_invoice_details


# --------------------------------------------------
# Page Configuration
# --------------------------------------------------

st.set_page_config(
    page_title="Invoice Details",
    page_icon="📄",
    layout="wide",
)


# --------------------------------------------------
# Custom Styling
# --------------------------------------------------

st.markdown(
    """
    <style>
        .stApp {
            background-color: var(--background-color);
            background-image:
                radial-gradient(
                    900px 500px at 0% -10%,
                    rgba(99,102,241,0.14),
                    transparent 60%
                ),
                radial-gradient(
                    900px 500px at 100% 0%,
                    rgba(16,185,129,0.12),
                    transparent 55%
                );
            background-attachment: fixed;
        }

        [data-testid="stHeader"] {
            background: transparent;
        }

        .block-container {
            padding-top: 0.7rem;
            padding-left: 3.5rem;
            padding-right: 1.5rem;
            padding-bottom: 2rem;
            max-width: 100% !important;
        }

        h1 {
            margin-top: 0;
            font-size: 2.1rem;
            font-weight: 750;
            letter-spacing: -0.03em;
            background: linear-gradient(90deg, #6366f1, #06b6d4);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }

        [data-testid="stCaptionContainer"] p {
            opacity: 0.68;
        }

        hr {
            border: none;
            height: 2px;
            background: linear-gradient(
                90deg,
                #6366f1,
                #06b6d4,
                #10b981,
                transparent
            );
            opacity: 0.85;
        }

        [data-testid="stDataFrame"] {
            border: 1px solid rgba(128,128,128,0.35);
            border-color: color-mix(
                in srgb,
                var(--text-color) 24%,
                transparent
            );
            border-radius: 16px;
            overflow: hidden;
            box-shadow: 0 10px 28px rgba(0,0,0,0.18);
        }

        [data-testid="stDataFrame"] [role="columnheader"] {
            text-transform: uppercase;
            letter-spacing: 0.06em;
            font-size: 0.74rem;
            font-weight: 700;
        }

        [data-testid="stSidebar"] {
            background-color: var(--secondary-background-color);
            border-right: 1px solid rgba(128,128,128,0.35);
            border-right-color: color-mix(
                in srgb,
                var(--text-color) 24%,
                transparent
            );
        }

        [data-testid="stAlert"] {
            border-radius: 12px;
            border: 1px solid rgba(128,128,128,0.35);
            border-color: color-mix(
                in srgb,
                var(--text-color) 20%,
                transparent
            );
        }

        .stButton > button {
            background: linear-gradient(90deg, #6366f1, #8b5cf6);
            color: #fff;
            border: none;
            border-radius: 10px;
            padding: 10px 18px;
            font-weight: 600;
            transition: all 0.18s ease;
        }

        .stButton > button:hover {
            color: #fff;
            transform: translateY(-1px);
            box-shadow: 0 8px 20px rgba(99,102,241,0.35);
        }

        footer {
            visibility: hidden;
        }
    </style>
    """,
    unsafe_allow_html=True,
)


# --------------------------------------------------
# Helper Functions
# --------------------------------------------------

def text_value(value):
    """Convert a value into a displayable string."""

    if value is None or value == "":
        return "N/A"

    return str(value)


def format_status(value):
    """Format a status for display."""

    if not value:
        return "Unknown"

    return str(value).replace("_", " ").upper()


def get_latest_invoice(invoice_id):
    """Fetch invoice details from the backend."""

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


def display_field(label, value):
    """Display an invoice field without making it editable."""

    st.write(f"**{label}**")
    st.write(text_value(value))


# --------------------------------------------------
# Page Header
# --------------------------------------------------

st.title("Invoice Details")

st.caption(
    "View complete invoice information, line items, "
    "and validation discrepancies."
)


# --------------------------------------------------
# Selected Invoice ID
# --------------------------------------------------

invoice_id = st.session_state.get("selected_invoice_id")

if not invoice_id:
    st.warning(
        "Please select an invoice from the Invoice page."
    )

    if st.button("Go to Invoices"):
        st.switch_page("pages/1_Invoices.py")

    st.stop()


# Display the complete Invoice ID, including long IDs.

st.subheader("Invoice ID")

st.markdown(
    f"""
    <div style="
        padding: 14px 18px;
        border: 1px solid rgba(128,128,128,0.35);
        border-radius: 12px;
        overflow-wrap: anywhere;
        word-break: break-word;
        white-space: normal;
        font-size: 1.1rem;
        font-weight: 600;
        line-height: 1.6;
    ">
        {html.escape(str(invoice_id))}
    </div>
    """,
    unsafe_allow_html=True,
)

st.divider()


# --------------------------------------------------
# Fetch Invoice Details
# --------------------------------------------------

try:
    with st.spinner("Loading invoice details..."):
        invoice = get_latest_invoice(invoice_id)

except requests.RequestException as exc:
    st.error(
        f"Unable to connect to the backend: {exc}"
    )
    st.stop()

except (ValueError, TypeError) as exc:
    st.error(
        f"Unable to process invoice details: {exc}"
    )
    st.stop()

except Exception as exc:
    st.error(
        f"Unable to fetch invoice details: {exc}"
    )
    st.stop()


# --------------------------------------------------
# Extract Invoice Information
# --------------------------------------------------

line_items = invoice.get("line_items") or []
discrepancies = invoice.get("discrepancies") or []


# --------------------------------------------------
# 1. Invoice Summary
# --------------------------------------------------

st.header("1. Invoice Summary")

col1, col2 = st.columns(2)

with col1:
    display_field(
        "Invoice Number",
        invoice.get("invoice_number"),
    )

    display_field(
        "Vendor Name",
        invoice.get("vendor_name"),
    )
with col2:
    display_field(
            "Validation Status",
            format_status(invoice.get("validation_status"))
        )
    
    display_field(
        "Current discrepancies",
        len("discrepancies"),
    )


# --------------------------------------------------
# 2. Invoice Header
# --------------------------------------------------

st.divider()

st.header("2. Invoice Header")

st.caption(
    "Complete invoice information displayed in read-only mode."
)


# Preserve all the original invoice header fields.

header_fields = [
    ("Invoice Number", "invoice_number"),
    ("Vendor Name", "vendor_name"),
    ("Purchase Order Number", "po_number"),
    ("Invoice Date", "invoice_date"),
    ("Currency", "currency"),
    ("Subtotal", "subtotal"),
    ("Tax Amount", "tax_amount"),
    ("Total Amount", "total_amount"),
    ("Validation Status", "validation_status"),
    ("Recommendation", "recommendation"),
]


col1, col2 = st.columns(2)

for index, (label, field) in enumerate(header_fields):

    target_column = col1 if index % 2 == 0 else col2

    with target_column:

        value = invoice.get(field)

        if field == "validation_status":
            value = format_status(value)

        display_field(label, value)


# --------------------------------------------------
# 3. Line Items
# --------------------------------------------------

st.divider()

st.header("3. Line Items")

st.caption(
    "All line-item information returned by the backend."
)


if line_items:

    line_items_df = pd.DataFrame(line_items)

    st.dataframe(
        line_items_df,
        use_container_width=True,
        hide_index=True,
    )

else:
    st.info(
        "No line items are available for this invoice."
    )


# --------------------------------------------------
# 4. Discrepancies
# --------------------------------------------------

st.divider()

st.header("4. Discrepancies")

st.caption(
    "Review the discrepancies detected during invoice validation."
)


if discrepancies:

    discrepancies_df = pd.DataFrame(discrepancies)

    st.dataframe(
        discrepancies_df,
        use_container_width=True,
        hide_index=True,
    )

    st.write(
        f"**Total Discrepancies:** {len(discrepancies)}"
    )

else:
    st.success(
        "No discrepancy records were returned for this invoice."
    )


# --------------------------------------------------
# Back to Invoices
# --------------------------------------------------

st.divider()

if st.button("Back to Invoices"):
    st.switch_page("pages/1_Invoices.py")
