import streamlit as st
from service import ApiError
from service import fetch_invoice_ids
from service import agent_query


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

            footer{ visibility: hidden; }

        </style>
    """,
    unsafe_allow_html=True
)




st.set_page_config(page_title="Invoice Query",
                   layout="wide")


st.title("Invoice Query")
st.caption("Ask questions about your invoices using AI.")
st.divider()

@st.cache_data(ttl=60)
def get_invoice_ids():
    try:
        data=fetch_invoice_ids()
        if isinstance(data,dict):
            data=data.get("invoice_ids",[])
        elif isinstance(data, list):
            data=data
        return sorted({
            str(invoice_id)
            for invoice_id in data if invoice_id is not None
        })

    except (ApiError,ValueError, AttributeError):
        return []


SAMPLE_QUESTIONS=[
    "List all the vendors",
    "What is the total tax in 2025?",
    "Explain this invoice",
    "List the discrepancies, if any",
    "What is the total amount spent across all invoices?",
    "Which invoices are still pending approval?",
    "Show me the top 5 highest value invoices",
    "What is the payment due date for this invoice?",
    "Summarize the line items in this invoice",
]

if "query_text" not in st.session_state:
    st.session_state["query_text"]=""

with st.expander("💡 Sample questions (click to try)", expanded=False):
    st.caption("Quick placeholders for dummy testing — click one to fill the question box below.")
    cols=st.columns(2)
    for index, sample_question in enumerate(SAMPLE_QUESTIONS):
        with cols[index % 2]:
            if st.button(sample_question, key=f"sample_q_{index}", use_container_width=True):
                st.session_state["query_text"]=sample_question
                st.rerun()

query=st.text_area(
    "Your question",
    placeholder="e.g. Why did this invoice fail validation?",
    height=120,
    key="query_text"
)

invoice_ids=get_invoice_ids()

selected_invoice=st.selectbox(
    "Filter by invoice ID (optional)",
    options=["All Invoices"] + invoice_ids,
    help="Search for an invoice ID ir leave the filter unchanged to query all invoices."
)

st.caption("You can submit a question with or without an invoice filter")


if st.button(
    "Submit  Query",
    type="primary",
    use_container_width=True,
    disabled=st.session_state.get("rag_processing", False),
    on_click=lambda: st.session_state.update(rag_processing=True, rag_outcome=None),
):
    pass

if st.session_state.get("rag_processing", False):
    if not query.strip():
        st.session_state["rag_outcome"]=("warning", "Please enter a question first.")
    else:
        invoice_filter=None if selected_invoice=="All Invoices" else selected_invoice

        with st.spinner("Getting your answer..."):
            try:
                st.session_state["rag_outcome"]=("ok", agent_query(query.strip(),invoice_filter))
            except ApiError as e:
                st.session_state["rag_outcome"]=("error", f"Backend request failed: {e}")
            except ValueError:
                st.session_state["rag_outcome"]=("error", "the backend did not return valid json")
    st.session_state["rag_processing"]=False
    st.rerun()

outcome=st.session_state.get("rag_outcome")
if outcome:
    kind, value=outcome
    if kind=="warning":
        st.warning(value)
    elif kind=="error":
        st.error(value)
    else:
        result=value
        st.subheader("Query Response")

        if isinstance(result,dict):
            cache_hit=result.get("cache_hit",False)
            if cache_hit is True:
                st.success("⚡Cache Hit")
                st.markdown(
                """
                    <div style="
                        display: flex;
                        align-itmes:center;
                        gap:8px;
                        margin-top:15px;
                    ">
                    <span style="font-size: 25px;"></span>
                    <span style="
                        font-size: 16px;
                        font-weight:600;
                        color:#16a34a;
                    ">
                        Cache Hit
                    </span>
                    </div>
                """,
                unsafe_allow_html=True
            )
                
            rag_metrics=result.get("rag_metrics",{})
            st.subheader("RAG METRICS")

            if isinstance(rag_metrics,dict) and rag_metrics:
                cols=st.columns(len(rag_metrics))
                for col, (name, value) in zip(cols,rag_metrics.items()):
                    with col:
                        st.metric(
                            label=name.replace("_","").title(), 
                            value=round(value,4) if isinstance(value,(int,float)) else value)
            else:
                st.info("No RAG metrics available")

        if isinstance(result,dict) and "answer" in result:
            st.markdown(result["answer"])
        else:
            st.error("Answer not found in the backend response.")
