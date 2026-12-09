from typing import Literal, Optional
from litellm import completion
from pydantic import BaseModel, Field
from app.rag_graph.state import RagState
import os

region = os.getenv("AWS_REGION", "us-east-1")

class QueryClassification(BaseModel):
    query_type: Literal['structured','open_ended']
    invoice_id: Optional[str] = None
    intent: Literal["vendor_list", "tax_total_by_year", "invoice_lookup"]
    year: Optional[int] = None


def classify_node(state: RagState):
    """Classify the query in the given agent state."""
    query = state['query']
    invoice_id = state.get('invoice_id','')
    

    response = completion(
        model="bedrock/us.anthropic.claude-haiku-4-5-20251001-v1:0",

        messages = [
            {
                "role": "system",
                "content": """
                You are a classifier agent.
                You are given user query and invoice_id(optional).
                Your task it to classify the query into exactly one category: structured or open_ended.

                Classification Rules:
                1. structured: 
                             - vendor_list: asks for vendors across all invoices, such as "list all vendors".
                            - tax_total_by_year: asks for a total of invoice tax over a year or date period.
                                For a named year, return that year. For "this year", return the current year.
                            - invoice_lookup: asks about a specific invoice or a field in one invoice.
                                query for specific values, fields, records, or information that can be retrieved directly from the sql.
                                query related to "supdations made in the invoice"0 or human feedback or human audit.
                2. open_ended: query requiring semantic retrieval,explanations or summaries that cannot be answered directly from the records from sql.

                3. Also, if the provided invoice_id is empty, then extract the invoice ID if mentioned in the user query.
                4. If no invoice ID then return null.

                5. Query Scope: query about "the invoice" refer to one specific invoice unless the user explicitly requests information across multiple invoices.

                6. Cross Invoice Queries: 
                    use "structured" type for exact counts, totals and aggregates. 
                    use "open-ended" retrieval for semantic summaries and explanations across invoices. 

                Return JSON matching the provided schema
                """
            },
            {
                "role": "user",
                "content": f"User Query: {query}\n invoice_id: {invoice_id}"
            }
        ],
        response_format=QueryClassification,
        temperature=0,
        max_tokens=300,
        aws_region_name=region
    )

    content = response.choices[0].message.content

    result = QueryClassification.model_validate_json(content)

    invoice_id = invoice_id or result.invoice_id

    return {
        "query_type": result.query_type,
        "structured_intent": result.intent,
        "invoice_id": invoice_id or None,
        "query_year": result.year,
    }
