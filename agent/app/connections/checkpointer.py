import os
import logging
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.conninfo import make_conninfo
from contextlib import contextmanager
from app.connections.redis_config import get_redis_client
from app.database.models import InvoiceAudit
from app.connections.postgres_config import SessionLocal
from sqlalchemy import select
logger = logging.getLogger(__name__)
DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise ValueError("DATABASE_URL not found. Please Set it in the .env file")

@contextmanager
def get_checkpointer():
    psycopy_url = DATABASE_URL.replace("postgresql+psycopg://","postgresql://")
    conn_string = make_conninfo(psycopy_url,options="-csearch_path=langgraph,public")

    with PostgresSaver.from_conn_string(conn_string) as checkpointer :
        checkpointer.setup()
        yield checkpointer
REDIS_CHECKSUM_PREFIX = "invoice_auditor:processed:sha256:"
def _redis_key(checksum: str) -> str:
    return f"{REDIS_CHECKSUM_PREFIX}{checksum}"


def is_checksum_processed(checksum: str) -> bool:
    """
    Check Redis first, then PostgreSQL.

    Redis hit:
        Already processed; skip immediately.

    Redis miss:
        Query PostgreSQL, the permanent source of truth.

    If PostgreSQL contains the checksum, repopulate Redis.
    """
    if not checksum:
        raise ValueError("A non-empty file checksum is required")

    redis_client = None

    # 1. Fast Redis lookup.
    try:
        redis_client = get_redis_client()

        if redis_client.get(_redis_key(checksum)) is not None:
            logger.info("Checksum found in Redis: %s", checksum)
            return True

    except Exception:
        # Redis is a cache. A Redis failure should not prevent
        # the PostgreSQL lookup.
        logger.exception("Redis checksum lookup failed; checking PostgreSQL")

    # 2. Permanent PostgreSQL lookup.
    with SessionLocal() as session:
        existing = session.scalar(
            select(InvoiceAudit.invoice_id).where(
                InvoiceAudit.file_checksum == checksum
            ).limit(1)
        )

    if existing is None:
        return False

    logger.info("Checksum found in PostgreSQL: %s", checksum)

    # 3. Warm Redis for the next lookup.
    if redis_client is not None:
        try:
            redis_client.set(_redis_key(checksum), str(existing))
        except Exception:
            logger.exception("Failed to cache existing checksum in Redis")

    return True


def mark_checksum_processed(checksum: str, invoice_id: str) -> None:
    """
    Cache a checksum only after the PostgreSQL transaction commits.
    """
    if not checksum:
        raise ValueError("A non-empty file checksum is required")

    try:
        redis_client = get_redis_client()
        redis_client.set(_redis_key(checksum), str(invoice_id))
        logger.info("Cached processed checksum in Redis: %s", checksum)
    except Exception:
        # PostgreSQL remains authoritative. A failed cache write
        # must not turn a committed invoice into a failed audit.
        logger.exception("Failed to cache checksum in Redis: %s", checksum)
