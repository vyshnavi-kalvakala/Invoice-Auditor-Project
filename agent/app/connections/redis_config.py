import logging
import os
from functools import lru_cache
import redis
from redis import Redis

logger = logging.getLogger(__name__)

REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")

if not REDIS_URL:
    raise ValueError("REDIS_URL not found. Please Set it in the .env file")


@lru_cache(maxsize=1)
def get_redis_client() -> Redis:
    """Return the shared Redis client with a connection pool."""

    return redis.Redis.from_url(
        REDIS_URL,
        decode_responses=True,
        socket_connect_timeout=1,
        socket_timeout=2,
        health_check_interval=30,
    )


def get_redis() -> Redis | None:
    """Return the client if Redis is reachable; otherwise return None."""
    client = get_redis_client()

    try:
        client.ping()
        return client
    except redis.RedisError as exc:
        logger.warning("Redis unavailable; cache will be skipped: %s", exc)
        return None

redis_client = get_redis_client()
