from app.rag_graph.state import RagState

def prepare_retry_node(state: RagState):
    retry_count = state.get("retry_count",0) + 1
    scores = state.get("rag_scores",{}) 
    faithfulness = scores.get("faithfulness",0.0)
    response_relevancy = scores.get("response_relevancy",0.0)
    context_relevance = scores.get("context_relevance",0.0)

    query_type = state.get("query_type")

    if query_type == "structured":
        strategy = "regenerate_answer"
    elif context_relevance < 0.7:
        strategy = "rewrite_query"
    else:
        strategy = "regenerate_answer"
    feedback = (
        f"Previous answer failed evaluation.\n"
        f"Faithfulness: {faithfulness:.2f}\n"
        f"Answer Relevance: {response_relevancy:.2f}\n"
        f"Context Relevance: {context_relevance:.2f}\n"
        f"Improve teh answer while preserving the original question and invoice facts"
    )

    return {
        "retry_feedback": feedback,
        "retry_count": retry_count,
        "retry_strategy": strategy
    }