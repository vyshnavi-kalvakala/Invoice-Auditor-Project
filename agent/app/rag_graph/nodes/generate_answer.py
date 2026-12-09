from litellm import completion
from app.rag_graph.state import RagState
import json
import logging
import os

logger = logging.getLogger(__name__)

region = os.getenv("AWS_REGION", "us-east-1")

LLM_MODEL = "bedrock/us.anthropic.claude-haiku-4-5-20251001-v1:0"

def generate_answer(state: RagState):
    """Generate the Final Answer using the given context and data"""
    query = state['query']
    query_type = state.get("query_type","open_ended")

    if query_type == "structured":
        structured_data = state.get("structured_data")
        print(f"STRUCTURED_DATA: {structured_data}")
        if not structured_data:
            return {
                "answer": state.get(
                    "answer",
                    "I could not find sufficient information to answer that question",
                ),
                "rag_scores": {},
                "evaluation_passed": True,
                "manual_review_required": False,
            }
        context = json.dumps(structured_data,ensure_ascii=False,default=str)
    else:
        context = state.get("context","").strip()

        if not context:
            return {
                "answer": "No Relevant invoice-audit information was found"
            }
    try:
        
        response = completion(
            model=LLM_MODEL,

            messages = [
                {
                    "role": "system",
                    "content": """
                    You are an invoice audit assistant. Please follow the given instructions.

                    ### Instructions:
                    1. You are given user query and evidence data.
                    2. Your task is to answer the user query only using the given evidence data.
                    3. Do not use your own knowledge or change/invent any new facts.
                    4. If the evidence is not suffient then, tell that.
                    5. Return only a concise answer.
                    """
                },
                {
                    "role": "user",
                    "content": f"User Question: {query}\n Evidence :{context}"
                }
            ],
            temperature=0.7,
            max_tokens=800,
            aws_region_name=region
        )
        answer = response.choices[0].message.content.strip()

        logger.info(f"LLM Response Generated Successfully")

        result = {
            "answer": (
                answer.strip()
                if answer
                else "Unable to generate an answer from the available context"
            )
        }

        if query_type == "structured":
            result.update(
                {
                    "rag_scores": {},
                    "evaluation_passed": True,
                    "manual_review_required": False,
                }
            )

        return result

    except Exception as e:
        logger.exception("Qdrant document retrieval failed")
        return { "answer": "An Error occured while generating the answer." }
