
import os
import threading

from qdrant_client import models
from qdrant_client.http.exceptions import UnexpectedResponse

from app.connections.qdrant_config import get_qdrant_client

COLLECTION_NAME = os.getenv(
    "COLLECTION_NAME",
    "invoice_documents",
)
DEFAULT_TOP_K = 5
VECTOR_SIZE = 1536

# Shared by all threads importing this module in the same process.
_collection_lock = threading.RLock()


def create_collection() -> None:
    """Thread-safe, idempotent Qdrant collection initialization."""

    with _collection_lock:
        client = get_qdrant_client()

        existing = {
            collection.name
            for collection in client.get_collections().collections
        }

        if COLLECTION_NAME in existing:
            print(f"Collection already exists: {COLLECTION_NAME}")
            return

        try:
            client.create_collection(
                collection_name=COLLECTION_NAME,
                vectors_config=models.VectorParams(
                    size=VECTOR_SIZE,
                    distance=models.Distance.COSINE,
                ),
            )

            print(f"Created collection: {COLLECTION_NAME}")

        except UnexpectedResponse:
            # Another process may have created the collection
            # after our existence check. Confirm before suppressing
            # the exception.
            existing = {
                collection.name
                for collection in client.get_collections().collections
            }

            if COLLECTION_NAME not in existing:
                raise

            print(
                "Collection was created concurrently: "
                f"{COLLECTION_NAME}"
            )


def recreate_collection() -> None:
    """Delete and recreate the derived vector collection."""
    with _collection_lock:
        client = get_qdrant_client()
        existing = {
            collection.name
            for collection in client.get_collections().collections
        }

        if COLLECTION_NAME in existing:
            client.delete_collection(COLLECTION_NAME)

        create_collection()
