import hashlib
import json
from app.connections.redis_config import get_redis_client
import logging

logger = logging.getLogger(__name__)

CACHE_TTL=3600

def generate_cache_key(
    query: str,
    invoice_id: str | None
) -> str:

    payload = {
        "query":  "".join(query.strip().lower().split()),
        "invoice_id": str(invoice_id) if invoice_id is not None else None
    }

    serialized = json.dumps(
        payload,
        sort_keys=True,
        separators=(",",":")
    )

    digest = hashlib.sha256(
        serialized.encode("utf-8")
    ).hexdigest()

    return f"invoice_auditor:query:{digest}"

def cache_answer(cache_key: str, answer: str, rag_metrics: dict[str,float], invoice_id: str | None = None) -> None:
    client = get_redis_client()

    pipe = client.pipeline()

    pipe.set(
        cache_key,
        json.dumps({"answer": answer, "rag_metrics": rag_metrics}),
        ex=CACHE_TTL
    )

    if invoice_id is not None:
        invoice_keys = f"invoice_auditor:invoice:{invoice_id}:cache_keys"
        pipe.sadd(invoice_keys, cache_key)
        # keep the tracking set alive at least as long as the entries it points at
        pipe.expire(invoice_keys, CACHE_TTL)

    pipe.execute()



def get_cached_answer(cache_key: str) -> dict | None:
    try:

        client = get_redis_client()

        cached_data = client.get(cache_key)

        if cached_data is None:
            return None

        if isinstance(cached_data,bytes):
            cached_data = cached_data.decode("utf-8")

        result = json.loads(cached_data)

        if not isinstance(result, dict) or not isinstance(result.get("answer"),str):
            logger.warning("Invalid cached answer for key: %s", cache_key)
            return None

        return result

    except Exception:
        logger.exception("Failed to retrieve answer from Redis")
        return None


def invalidate_invoice_cache(invoice_id: str) -> int:
    client = get_redis_client()

    invoice_keys = f"invoice_auditor:invoice:{invoice_id}:cache_keys"

    cached_keys = client.smembers(invoice_keys)

    if not cached_keys:
        return 0

    keys_to_delete = []

    for key in cached_keys:
        if isinstance(key,bytes):
            key = key.decode("utf-8")
        keys_to_delete.append(key)

    deleted_count = client.delete(*keys_to_delete,invoice_keys)

    logger.info(f"Invalidated {deleted_count} Redis keys for invoice {invoice_id}")

    return deleted_count - 1 if deleted_count > 0 else 0
