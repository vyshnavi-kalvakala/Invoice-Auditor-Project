from litellm import completion
from app.rag_graph.state import RagState
import json
import os

region = os.getenv("AWS_REGION", "us-east-1")

LLM_MODEL = "bedrock/us.anthropic.claude-haiku-4-5-20251001-v1:0"

def rewrite_query(state: RagState):
    """Generate the Final Answer using the given context and data"""
    original_query = state['query']    
    feedback = state.get("retry_feedback","")
    response = completion(
        model=LLM_MODEL,

        messages = [
            {
                "role": "system",
                "content": """
                You are an query optimization assistant.
                
                ### Instructions:
                1. You are given user original query
                2. Your task is to rewrite the query to improve document retrieval from a vector database.
                3. Make sure that the original query's intent is preserved.
                4. Make sure that if there is an invoice id - example - "aa430de5-f4a3-49cb-b73d-93fb34f57f9a", then preserve that..
                5. Do not invent invoice details
                6. Return only the rewritten retrival query.
                7. Generate a better retrieval query.
                """
            },
            {
                "role": "user",
                "content": f"User Question: {original_query}\n Evaluation Feedback: {feedback}"
            }
        ],
        temperature=0.7,
        max_tokens=800,
        aws_region_name=region
        )
    query = response.choices[0].message.content

    return {"query": query.strip() if query else original_query}
