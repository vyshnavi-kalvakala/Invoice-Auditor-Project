"""Durable checkpoints so a restart or review delay does not lose workflow progress."""

import json
import logging

from app.connections.redis_config import get_redis

logger = logging.getLogger(__name__)
KEY_PREFIX = "invoice_auditor:workflow:"
TTL_SECONDS = 7 * 24 * 3600


class RedisWorkflowStore:
    def load(self, key):
        try:
            client = get_redis()
            raw = client.get(KEY_PREFIX + key) if client else None
            return json.loads(raw) if raw else None
        except Exception:
            logger.exception("Workflow checkpoint load failed")
            return None

    def save(self, key, run):
        try:
            client = get_redis()
            if client:
                client.set(KEY_PREFIX + key, json.dumps(run, default=str), ex=TTL_SECONDS)
        except Exception:
            logger.exception("Workflow checkpoint save failed")

    def delete(self, key):
        try:
            client = get_redis()
            if client:
                client.delete(KEY_PREFIX + key)
        except Exception:
            logger.exception("Workflow checkpoint delete failed")


workflow_store = RedisWorkflowStore()
