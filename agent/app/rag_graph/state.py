from typing import Any, Optional, Literal
from langgraph.graph import MessagesState


class RagState(MessagesState):
    query: str
    invoice_id: Optional[str]
    session_id: Optional[str]
    query_type: Literal['structured','open_ended']

    structured_intent: Literal[
        "vendor_list",
        "tax_total_by_year",
        "invoice_lookup",
    ]
    query_year: Optional[int]
    retrieved_documents: list[dict[str, Any]]
    reranked_documents: list[dict[str, Any]]
    augmented_documents: list[dict[str, Any]]
    structured_data: list[dict[str, Any]]
    
    context: str

    # Final Answer after processing the query
    answer: str

    # RAG Evaluation
    rag_scores: dict[str, float]
    rag_average_score: float
    evaluation_passed: bool
    manual_review_required: bool

    # Retry Count (Max Allowed: 3 attempts)
    retry_count: int

    retry_strategy: Literal[ "rewrite_query", "regenerate_answer", "none" ]
    retry_feedback: str

    guardrail_blocked: bool
    guardrail_flags: list[str]
