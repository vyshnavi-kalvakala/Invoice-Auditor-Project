from typing import Literal

from app.rag_graph.state import RagState

def route_after_generation(
    state: RagState,
) -> Literal["end", "evaluate_ragas"]:
    """
    Route according to the query type.
    Structured Queries do not require RAG evaluation
    Open-ended Queries require RAG evaluation
    """

    query_type = state.get("query_type")

    if query_type == "structured":
        return "end"
    return "evaluate_ragas"
