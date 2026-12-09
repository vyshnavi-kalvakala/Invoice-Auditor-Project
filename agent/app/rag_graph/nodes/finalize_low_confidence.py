from app.rag_graph.state import RagState


def finalize_low_confidence(state: RagState) -> dict:
    """Replace an answer that still fails evaluation after all retries."""
    retry_count = state.get("retry_count", 0)
    average_score = state.get("rag_average_score", 0.0)

    return {
        "answer": (
            "I could not produce a sufficiently grounded answer after "
            f"{retry_count} retries (RAG score: {average_score:.2f}). "
            "Please review the invoice and its audit report manually."
        ),
        "evaluation_passed": False,
        "manual_review_required": True,
    }
