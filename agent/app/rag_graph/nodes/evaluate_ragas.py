import logging

from datasets import Dataset
from ragas import evaluate 
from ragas.metrics import Faithfulness, ResponseRelevancy,ContextRelevance
from app.rag.evaluation_config import evaluator_llm, evaluator_embeddings
from app.rag_graph.state import RagState


logger = logging.getLogger(__name__)

ACCEPTANCE_THRESHOLD = 0.7



faithfulness_metric = Faithfulness(llm=evaluator_llm)
response_relevancy_metric = ResponseRelevancy(llm=evaluator_llm,embeddings=evaluator_embeddings)
context_relevance_metric = ContextRelevance(llm=evaluator_llm)

def evaluate_ragas(state: RagState):
    """Evaluate the open-ended invoice answer using RAGAS"""

    query = state["query"]
    answer = state.get("answer","").strip()

    context = state.get("context", "").strip()
    contexts = [context] if context else []

    if not answer or not contexts:
        return {
            "rag_scores": {},
            "rag_average_score": 0.0,
            "evaluation_passed": False,
        }


    try:

        dataset = Dataset.from_dict(
            {
                "user_input": [query],
                "response": [answer],
                "retrieved_contexts": [contexts]
            }
        )

        result = evaluate(
            dataset=dataset,
            metrics=[faithfulness_metric,response_relevancy_metric,context_relevance_metric],
            embeddings=evaluator_embeddings,
            raise_exceptions=True
        )

        scores_df = result.to_pandas()
        scores = scores_df.iloc[0].to_dict()

        faithfulness_score = float(scores["faithfulness"])
        response_relevancy_score = float(scores["answer_relevancy"])
        context_relevance_score = float(scores["nv_context_relevance"])

        metric_scores = [faithfulness_score,response_relevancy_score,context_relevance_score]

        if not all(0.0 <= score <= 1.0 for score in metric_scores):
            raise ValueError(f"RAGAS returned invalid scores: {metric_scores}")

        average_score = sum(metric_scores)/ len(metric_scores)

        evaluation_passed = (average_score > ACCEPTANCE_THRESHOLD)


        return {
            "rag_scores": {
                "faithfulness": faithfulness_score,
                "response_relevancy": response_relevancy_score,
                "context_relevance" : context_relevance_score
            },
            "rag_average_score": average_score,
            "evaluation_passed": evaluation_passed,
        }

    except Exception as e:
        logger.exception("RAGAS evaluation failed")

        return {
            "rag_scores": {},
            "rag_average_score": 0.0,
            "evaluation_passed": False,
        }
