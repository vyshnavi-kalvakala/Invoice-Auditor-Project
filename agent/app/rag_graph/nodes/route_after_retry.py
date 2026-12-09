from typing import Literal
from app.rag_graph.state import RagState

def route_after_retry(state: RagState) -> Literal["rewrite_query","generate_answer"]:
    strategy = state.get("retry_strategy")

    if strategy == "rewrite_query":
        return "rewrite_query"
    return "generate_answer"