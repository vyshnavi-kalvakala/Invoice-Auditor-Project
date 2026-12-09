import os 

from qdrant_client import QdrantClient

QDRANT_URL = os.getenv("QDRANT_URL", "http://qdrant:6333")

if not QDRANT_URL:
    raise ValueError("QDRANT_URL not found. Please Set it in the .env file")

qdrant_client = QdrantClient(
    url=QDRANT_URL,
    timeout=30
)

def get_qdrant_client() -> QdrantClient:
    """Return the shared Qdrant client."""
    return qdrant_client
