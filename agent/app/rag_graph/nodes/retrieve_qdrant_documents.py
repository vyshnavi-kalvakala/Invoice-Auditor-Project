from app.rag_graph.state import RagState
from qdrant_client import models
from app.connections.qdrant_config import get_qdrant_client
from app.rag.embeddings import embed_texts
from app.rag.qdrant_setup import COLLECTION_NAME, DEFAULT_TOP_K
import logging

logger = logging.getLogger(__name__)

def retrieve_qdrant_documents(state: RagState):
    """
    Retrieve Relevent Documents from Qdrant Vector Database
    
    if invoice_id is provided -> filter by invoice_id
    else search through entire invoices.
    """

    query = state['query']
    invoice_id = state.get('invoice_id')

    try:
        query_vectors = embed_texts([query])

        if not query_vectors:
            raise ValueError("Embedding Model returned no vectors.")

        query_vector = query_vectors[0]

        client = get_qdrant_client()

        query_filter = None

        if invoice_id:
            query_filter = models.Filter(
                must=[
                    models.FieldCondition(
                        key="invoice_id",
                        match=models.MatchValue(value=invoice_id)
                    )
                ]
            )

        response = client.query_points(
            collection_name=COLLECTION_NAME,
            query=query_vector,
            query_filter=query_filter,
            limit=DEFAULT_TOP_K,
            with_payload=True,
            with_vectors=False,
        )

        retrieved_documents = []

        for point in response.points:
            payload = point.payload or {}
            chunk_text = payload.get("chunk_text","")
            if not chunk_text:
                continue
            retrieved_documents.append(
                {
                    "invoice_id": payload.get("invoice_id"),
                    "chunk_id": payload.get("chunk_id"),
                    "source_type": payload.get("source_type"),
                    "chunk_text": payload.get("chunk_text"),
                    "score": point.score,
                }
            )

        logger.info(
            "Retrieved %d chunks for invoice_id=%s",
            len(retrieved_documents),
            invoice_id,
        )

        return {
            "retrieved_documents": retrieved_documents,
        }
    except Exception as e:
        logger.exception("Qdrant document retrieval failed")
        return { "retrieved_documents": [] }
