import streamlit as st

from service import fetch_dashboard_summary, ApiError


st.set_page_config(
    page_title="AI Invoices Auditor",
    layout="wide",
    initial_sidebar_state="expanded"
)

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

        .block-container{
            padding-top: 2.5rem;
            padding-bottom: 3rem;
            max-width: 1400px;
        }

        h1{
            font-size: 2.1rem;
            font-weight: 750;
            letter-spacing: -0.03em;
            background: linear-gradient(90deg, #6366f1, #06b6d4);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }

        h2{
            font-weight: 680;
            letter-spacing: -0.02em;
        }

        /* Cards */

        .card{
            background:var(--secondary-background-color);
            color: var(--text-color);
            padding: 20px;
            border-radius: 12px;
            border: 1px solid rgba(128,128,128,0.3);
        }

        [data-testid="stVerticalBlockBorderWrapper"]{
            position: relative;
            overflow: hidden;
            background: var(--secondary-background-color);
            border: 1px solid rgba(128,128,128,0.35);
            border-color: color-mix(in srgb, var(--text-color) 24%, transparent);
            border-radius: 16px;
            box-shadow: 0 10px 28px rgba(0,0,0,0.18);
            transition: transform 0.2s ease, box-shadow 0.2s ease, border-color 0.2s ease;
        }

        

        [data-testid="stVerticalBlockBorderWrapper"]::before{
            content: "";
            position: absolute;
            top: 0; left: 0; right: 0;
            height: 4px;
            background: linear-gradient(90deg, #6366f1, #8b5cf6);
        }

        [data-testid="stVerticalBlockBorderWrapper"]:hover{
            transform: translateY(-3px);
            box-shadow: 0 18px 38px rgba(0,0,0,0.28);
            border-color: color-mix(in srgb, var(--text-color) 45%, transparent);
        }

        /* A different accent per metric column */
        [data-testid="stColumn"]:nth-of-type(2) [data-testid="stVerticalBlockBorderWrapper"]::before{
            background: linear-gradient(90deg, #10b981, #34d399);
        }
        [data-testid="stColumn"]:nth-of-type(3) [data-testid="stVerticalBlockBorderWrapper"]::before{
            background: linear-gradient(90deg, #f43f5e, #fb7185);
        }
        [data-testid="stColumn"]:nth-of-type(4) [data-testid="stVerticalBlockBorderWrapper"]::before{
            background: linear-gradient(90deg, #f59e0b, #fbbf24);
        }

        [data-testid="stColumn"]:nth-of-type(1) [data-testid="stMetricValue"]{ color: #6366f1; }
        [data-testid="stColumn"]:nth-of-type(2) [data-testid="stMetricValue"]{ color: #10b981; }
        [data-testid="stColumn"]:nth-of-type(3) [data-testid="stMetricValue"]{ color: #f43f5e; }
        [data-testid="stColumn"]:nth-of-type(4) [data-testid="stMetricValue"]{ color: #f59e0b; }

        div[data-testid="stMetric"]{ padding: 18px 20px 16px; }

        [data-testid="stMetricLabel"] p{
            font-size: 0.78rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.07em;
            opacity: 0.65;
        }

        [data-testid="stMetricValue"]{
            font-size: 2.1rem;
            font-weight: 750;
            letter-spacing: -0.03em;
        }

        /* Sidebar */
        [data-testid="stSidebar"]{
            background-color: var(--secondary-background-color);
            border-right: 1px solid rgba(128,128,128,0.35);
            border-right-color: color-mix(in srgb, var(--text-color) 24%, transparent);
        }

        hr{
            border: none;
            height: 2px;
            background: linear-gradient(90deg, #6366f1, #06b6d4, #10b981, transparent);
            opacity: 0.85;
        }

        /* Buttons */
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

        footer{ visibility: hidden; }

    </style>
    """,
    unsafe_allow_html=True
)


st.title("AI Invoice Auditor")

st.caption(
    "Monitor invoice processing, validation results, "
    "and items requiring human review."
)


st.divider()
st.header("Dashboard Overview")

try:
    summary = fetch_dashboard_summary()
except ApiError as exc:
    st.error(f"Failed to load dashboard summary: {exc}")
    summary = {
        "total_invoices": 0,
        "passed_invoices": 0,
        "failed_invoices": 0,
        "manual_review_invoices": 0,
    }

col1, col2, col3, col4 = st.columns(4)


with col1:
    with st.container(border=True):
        st.metric(
            label="Total Invoices Processed",
            value=summary.get("total_invoices", 0)
        )

with col2:
    with st.container(border=True):
        st.metric(
            label="Passed Invoices",
            value=summary.get("passed_invoices", 0)
        )

with col3:
    with st.container(border=True):
        st.metric(
            label="Failed Invoices",
            value=summary.get("failed_invoices", 0)
        )

with col4:
    with st.container(border=True):
        st.metric(
            label="Requires Human Review",
            value=summary.get("manual_review_invoices", 0)
        )




