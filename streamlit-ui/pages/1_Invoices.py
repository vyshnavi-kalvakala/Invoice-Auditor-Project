import streamlit as st
import pandas as pd
from service import ApiError, list_invoices




st.markdown(
    """
        <style>

            
            .stApp{
                background-color: var(--background-color);
                background-image:
                    radial-gradient(900px 500px at 0% -10%, rgba(99,102,241,0.14), transparent 60%),
                    radial-gradient(900px 500px at 100% 0%, rgba(16,185,129,0.12), transparent 55%);
                background-attachment: fixed;
            }

            [data-testid="stHeader"]{ background: transparent; }

            .block-container {
                padding-top:0.7rem;
                padding-left:3.5rem;
                padding-right:1.5rem;
                padding-bottom:2rem;
                max-width:100% ! important;
            }

            h1{
                margin-top:0;
                font-size: 2.1rem;
                font-weight: 750;
                letter-spacing: -0.03em;
                background: linear-gradient(90deg, #6366f1, #06b6d4);
                -webkit-background-clip: text;
                -webkit-text-fill-color: transparent;
            }

            [data-testid="stCaptionContainer"] p{ opacity: 0.68; }
           hr{
                border: none;
                height: 2px;
                background: linear-gradient(90deg, #6366f1, #06b6d4, #10b981, transparent);
                opacity: 0.85;
            }

            /* Invoice table */
            [data-testid="stDataFrame"]{
                border: 1px solid rgba(128,128,128,0.35);
                border-color: color-mix(in srgb, var(--text-color) 24%, transparent);
                border-radius: 16px;
                overflow: hidden;
                box-shadow: 0 10px 28px rgba(0,0,0,0.18);
            }

            [data-testid="stDataFrame"] [role="columnheader"]{
                text-transform: uppercase;
                letter-spacing: 0.06em;
                font-size: 0.74rem;
                font-weight: 700;
            }

            /* Sidebar */
            [data-testid="stSidebar"]{
                background-color: var(--secondary-background-color);
                border-right: 1px solid rgba(128,128,128,0.35);
                border-right-color: color-mix(in srgb, var(--text-color) 24%, transparent);
            }

            /* Alerts */
            [data-testid="stAlert"]{
                border-radius: 12px;
                border: 1px solid rgba(128,128,128,0.35);
                border-color: color-mix(in srgb, var(--text-color) 20%, transparent);
            }

            .stButton > button{
                background: linear-gradient(90deg, #6366f1, #8b5cf6);
                color: #fff;
                border: none;
                border-radius: 10px;
                padding: 10px 18px;
                font-weight: 600;
                transition: all 0.18s ease;
            }
            
            .stButton > button:hover{
                color: #fff;
                transform: translateY(-1px);
                box-shadow: 0 8px 20px rgba(99,102,241,0.35);
            }

            .inv-header{
                text-transform: uppercase;
                letter-spacing: 0.06em;
                font-size: 0.74rem;
                font-weight: 700;
                opacity: 0.8;
                padding: 4px 2px;
            }

            .inv-cell{
                font-size: 0.88rem;
                padding: 10px 2px;
                overflow-wrap: anywhere;
            }

            hr.inv-sep{
                margin: 0.2rem 0 0.4rem 0;
            }


            footer{ visibility: hidden; }

            .inv-cell{
                white-space:nowrap ! important;
                overflow: hidden ! important;
                text-overflow: wllipse ! important;
                display: block;
                max-width:100%;
                font-size:0.78rem;
                padding: 10px 2px;
            }

            .inv-id{
                white-space:nowrap ! important;
                overflow: hidden ! important;
                text-overflow: wllipse ! important;
                display: block;
                max-width:100%;
                font-size:0.78rem;
                padding: 10px 2px;
            }

        </style>
    """,
    unsafe_allow_html=True
)

st.title("Invoices")

st.caption("Browse every processed invoice with its validation status and recommendation.")

st.divider()






columns = [
    "invoice_id",
    "invoice_number",
    "vendor_name",
    "po_number",
    "invoice_date",
    "currency",
    "total_amount",
    "validation_status",
    "recommendation"
]

df=pd.DataFrame(columns=columns)

try:
    
    data=list_invoices()

    if isinstance(data,dict):
        data=data.get(
            "reports",
            data.get("data",data.get("items",[]))
        )


    if isinstance(data,list) and data:
        df=pd.DataFrame(data).reindex(columns=columns)

except ApiError as exc:
    st.warning(
        f"Could not load invoices: {exc} "
        "Showing an empty invoice table."
    )

except ValueError:
    st.warning(
        "the backend returned an invalid JSON response."
    )




if not df.empty:
    # column_widths=[1.2, 1.4, 2, 1.4, 1.3, 1, 1.2, 1.4, 1.6, 1.3]

    header_cols=st.columns(len(columns)+1,gap="small")
    header_labels=[
        "Invoice ID",
        "Invoice Number",
        "Vendor",
        "PO Number",
        "Invoice Date",
        "Currency",
        "Total Amount",
        "Validation Status",
        "Recommendation",
        "View Details"
    ]

    for header_col, label in zip(header_cols, header_labels):
        header_col.markdown(f"<div class='inv-header'>{label}</div>", unsafe_allow_html=True)

    st.markdown("<hr class='inv-sep'>", unsafe_allow_html=True)

    for row_index, row in df.iterrows():
        row_cols=st.columns(len(columns)+1,gap="small")

        for value_col, column_name in zip(row_cols, columns):
            value=row[column_name]
            display_value=("-" if pd.isna(value) else str(value))
            value_col.markdown(f"<div class='inv-cell'>{display_value}</div>", unsafe_allow_html=True)

        if row_cols[-1].button("↗", key=f"view_details_{row_index}", help="View invoice details"):
            st.session_state["selected_invoice_id"]=str(row["invoice_id"])
            st.switch_page("pages/2_Invoice_Details.py")
    st.markdown(
        "<hr class='inv-sep'>",
        unsafe_allow_html=True
    )

else:
    st.info("No invoices available.")






# st.subheader("Invoice List")

# if not df.empty:
#     event=st.dataframe(
#         df,
#         use_container_width=True,
#         hide_index=True,
#         height=600,
#         on_select="rerun",
#         selection_mode="single-row"
#     )

#     if event.selection.rows:
#         selected_row=event.selection.rows[0]
#         invoice_id=str(df.iloc[selected_row]["invoice_id"])

#         st.session_state["selected_invoice_id"]=invoice_id

#         st.switch_page("pages/2_Invoice_Details.py")

# else:
#     st.info("No invoices available.")

