import os

from litellm import embedding

from app.observability import llm_metadata, observed_span, update_span_output


EMBEDDING_MODEL = os.getenv(
    "EMBEDDING_MODEL",
    "bedrock/amazon.titan-embed-text-v1"
)

def embed_texts(texts: list[str]) -> list[list[float]]:
    """Generate embeddings for batch of text chunks through LiteLLM"""

    if not texts:
        return []

    with observed_span(
        "rag / embed", tags=["rag-embed"],
        input={"texts": texts, "model": EMBEDDING_MODEL},
    ) as span:
        response = embedding(
            model=EMBEDDING_MODEL,
            input=texts,
            aws_region_name="us-east-1",
            metadata=llm_metadata("rag", "embed"),
            **({"no-log": True} if span is not None else {}),
        )
        ordered_data = sorted(response.data, key=lambda item: item["index"])
        vectors = [item["embedding"] for item in ordered_data]
        update_span_output(span, {
            "model": EMBEDDING_MODEL,
            "vector_count": len(vectors),
            "dimensions": [len(vector) for vector in vectors],
        })
        return vectors