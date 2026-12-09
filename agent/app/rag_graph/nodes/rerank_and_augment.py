import logging
from litellm import completion
from pydantic import BaseModel, Field
import os

from app.rag_graph.state import RagState

logger = logging.getLogger(__name__)

LLM_MODEL = "bedrock/us.anthropic.claude-haiku-4-5-20251001-v1:0"

TOP_K = 5
MAX_CONTEXT_CHARS = 16000

region = os.getenv("AWS_REGION", "us-east-1")

class ConfidenceScore(BaseModel):
    score: float = Field(
        description="Relevance score of the document for the user question"
    )


def rerank_and_augment(state: RagState):
    """Re-Rank retrieved invoice documents and assemble the most appropriate context for answer generation"""

    query = state['query']
    documents = state.get("retrieved_documents",[])

    if not documents:
        return {
            "reranked_documents": [],
            "augmented_documents": [],
            "context": ""
        }

    scored_documents = []

    try:
        for document in documents:
            chunk_text = document.get("chunk_text","").strip()

            if not chunk_text:
                continue
            response = completion(
                model=LLM_MODEL,

                messages = [
                    {
                        "role": "system",
                        "content": f"""
                        You are a relevance-ranking agent.
                        You are given user question and the document
                        Your Job is to evaluate how relevant the document is to the user's question.

                        Return result in valid JSON: {{"score": 0.0}}
                                                
                        Score between 0 and 1:
                        - 1 -> If the document strongly supports the document.
                        - 0.7 -> Slightly Less relevant.
                        - 0.4 -> Partially relevant.
                        - 0 -> Irrelevant.

                        Do not answer the question. 
                        Return only the score Value in json Format.
                        """
                    },
                    {
                        "role": "user",
                        "content": f"User Question: {query}\n evidence :{chunk_text[:6000]}"
                    }
                ],
                aws_region_name=region,
                response_format=ConfidenceScore,
                temperature=0,
                max_tokens=300
            )

            content = response.choices[0].message.content


            if not content:
                continue

            result = ConfidenceScore.model_validate_json(content)

            score = result.score

            if not 0 <= score <= 1:
                continue

            scored_documents.append({**document,"rerank_score": score})


        scored_documents.sort(key=lambda document: document["rerank_score"],reverse=True)

        reranked_documents = scored_documents[:TOP_K]

        context_parts = []
        augmented_documents = []

        current_length = 0

        for index, document in enumerate(reranked_documents,start=1):
            chunk_text = document["chunk_text"].strip()

            section = (
                f"[Evidence{index}]\n"
                f"Invoice ID: {document.get('invoice_id','Unknown')}\n"
                f"Source Type: {document.get('source_type','Unknown')}\n"
                f"Relevance score: {document.get('rerank_score')}\n"
                f"Content: {chunk_text}\n"
            )

            remaining = MAX_CONTEXT_CHARS - current_length

            if remaining <= 0:
                break
            if len(section) > remaining:
                section = section[:remaining]
            context_parts.append(section)
            current_length += len(section)

            augmented_documents.append(document)

        context = "\n\n------\n\n".join(context_parts)

        logger.info(
            "Reranked %d documents; augmented context with %d",
            len(scored_documents),
            len(augmented_documents),
        )

        return {
            "reranked_documents": reranked_documents,
            "augmented_documents": augmented_documents,
            "context": context,
        }

    except Exception as e:
        logger.exception("Re-Ranking and augmentation failed")

        fallback_documents = documents[:TOP_K]

        fallback_context = "\n\n------\n\n".join(
            f"Invoice ID: {doc.get('invoice_id','Unknown')}\n"
            f"Source Type: {doc.get('source_type','Unknown')}\n"
            f"Content: {doc.get('chunk_text','Unknown')}\n"
            for doc in fallback_documents if doc.get("chunk_text")
        )

        return {
            "reranked_documents": fallback_documents,
            "augmented_documents": fallback_documents,
            "context": fallback_context[:MAX_CONTEXT_CHARS],
        } 

        
