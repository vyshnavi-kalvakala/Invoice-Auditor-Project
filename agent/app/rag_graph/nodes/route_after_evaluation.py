from typing import Literal

from app.rag_graph.state import RagState

MAX_RETRIES = 3

def route_after_evaluation(
    state: RagState,
) -> Literal["end", "prepare_retry", "manual_review"]:
    """
    Route according to the evaluation_passed and retry_count.
    Structured Queries do not require RAG evaluation
    Open-ended Queries require RAG evaluation
    """
    evaluation_passed = state.get("evaluation_passed")
    retry_count = state.get("retry_count",0)
    should_retry = (not evaluation_passed and retry_count < MAX_RETRIES)

    if should_retry:
        return "prepare_retry"

    if evaluation_passed:
        return "end"

    return "manual_review"
