
import uuid

import pytest
from sqlalchemy import select

from app.connections.checkpointer import (
    is_checksum_processed,
    mark_checksum_processed,
    _redis_key,
)
from app.connections.redis_config import get_redis_client
from app.connections.postgres_config import SessionLocal
from app.database.models import InvoiceAudit


def test_checksum_redis_postgres_integration():
    redis_client = get_redis_client()
    checksum = uuid.uuid4().hex  # Unique test checksum
    key = _redis_key(checksum)
    invoice_id = None

    try:
        # 1. A new checksum should not exist in either store.
        redis_client.delete(key)

        assert is_checksum_processed(checksum) is False

        # 2. Insert a minimal audit record into PostgreSQL.
        with SessionLocal() as session:
            audit = InvoiceAudit(
                file_checksum=checksum,
                file_path="INV_EN_001.pdf",
            )
            session.add(audit)
            session.commit()
            invoice_id = audit.invoice_id

        # 3. Redis is empty, so the PostgreSQL fallback must detect it.
        redis_client.delete(key)

        assert is_checksum_processed(checksum) is True

        # The PostgreSQL hit should repopulate Redis.
        assert redis_client.get(key) is not None
        assert redis_client.get(key).decode() == str(invoice_id)

        # 4. Redis hit should detect the checksum immediately.
        assert is_checksum_processed(checksum) is True

        # 5. Explicit cache write should store the invoice ID.
        redis_client.delete(key)
        mark_checksum_processed(checksum, str(invoice_id))

        assert redis_client.get(key).decode() == str(invoice_id)

        print("PASS: Redis and PostgreSQL checksum integration")

    finally:
        redis_client.delete(key)

        # Delete only the test record, if it was created.
        if invoice_id is not None:
            with SessionLocal() as session:
                record = session.scalar(
                    select(InvoiceAudit).where(
                        InvoiceAudit.invoice_id == invoice_id
                    )
                )
                if record is not None:
                    session.delete(record)
                    session.commit()
