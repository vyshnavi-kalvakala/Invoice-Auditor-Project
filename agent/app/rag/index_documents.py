import json
import logging
import threading
import uuid
from langchain_text_splitters import RecursiveCharacterTextSplitter
from qdrant_client import models

from app.connections.qdrant_config import get_qdrant_client
from app.rag.embeddings import embed_texts
from app.rag.qdrant_setup import (
    COLLECTION_NAME,
    VECTOR_SIZE,
    create_collection,
    recreate_collection,
)


CHUNK_SIZE = 800
CHUNK_OVERLAP = 120
splitter = RecursiveCharacterTextSplitter(
    chunk_size=CHUNK_SIZE,
    chunk_overlap=CHUNK_OVERLAP
)
logger = logging.getLogger(__name__)
_rebuild_lock = threading.Lock()

def prepare_chunks(text: str) -> list[str]:
    """Keep short documents intact and split larger documents"""

    if not text or not text.strip():
        return []

    if len(text) <= CHUNK_SIZE:
        return [text]
    return splitter.split_text(text)



def create_point_id(invoice_id: str, source_type: str, chunk_id: int) -> str:
    """Generate UUID for each document chunk"""

    unique_key = f"{invoice_id}:{source_type}:{chunk_id}"

    return str(
        uuid.uuid5(uuid.NAMESPACE_URL,unique_key)
    )

def index_document(
    invoice_id: str,
    text: str,
    source_type: str,
    *,
    vendor: str | None = None,
    language: str | None = None,
) -> int:
    """Split, embed and index one document in Qdrant"""

    chunks = prepare_chunks(text)

    if not chunks:
        print(f"Skipping empty document: {invoice_id}:{source_type}")
        return 0

    vectors = embed_texts(chunks)

    if len(vectors) != len(chunks):
        raise ValueError("The number of embeddings does not match the number of chunks.")

    client = get_qdrant_client()

    points = []

    for chunk_id, (chunk,vector) in enumerate(zip(chunks,vectors)):
        if len(vector) != VECTOR_SIZE:
            raise ValueError(
                f"Expected {VECTOR_SIZE}-dimensional embedding, received "
                f"{len(vector)} dimensions. Check your embedding model and collection."
            )

        points.append(models.PointStruct(
            id=create_point_id(invoice_id,source_type,chunk_id),
            vector=vector,
            payload={
                "invoice_id": invoice_id,
                "source_type": source_type,
                "chunk_id": chunk_id,
                "chunk_text": chunk,
                "vendor": vendor,
                "language": language,
            }
        ))

    client.upsert(
        collection_name=COLLECTION_NAME,
        points=points,
        wait=True,
    )

    logger.info(
        "Indexed %d chunks for %s:%s",
        len(points),
        invoice_id,
        source_type,
    )

    return len(points)


def index_invoice_documents(
    invoice_id: str,
    translated_invoice_text: str,
    report_text: str,
    *,
    vendor: str | None = None,
    language: str | None = None,
) -> dict[str, int]:
    """Index complete invoice and audit-report documents."""

    create_collection()

    invoice_chunks = index_document(
        invoice_id=invoice_id,
        text=translated_invoice_text,
        source_type="invoice",
        vendor=vendor,
        language=language,
    )
    report_chunks = index_document(
        invoice_id=invoice_id,
        text=report_text,
        source_type="report",
        vendor=vendor,
        language=language,
    )

    return {
        "invoice_chunks": invoice_chunks,
        "report_chunks": report_chunks,
    }


def delete_invoice_documents(invoice_id: str) -> None:
    """Delete every vector belonging to one invoice."""
    client = get_qdrant_client()
    existing = {
        collection.name
        for collection in client.get_collections().collections
    }

    if COLLECTION_NAME not in existing:
        return

    client.delete(
        collection_name=COLLECTION_NAME,
        points_selector=models.FilterSelector(
            filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="invoice_id",
                        match=models.MatchValue(value=invoice_id),
                    )
                ]
            )
        ),
        wait=True,
    )


def _database_report(invoice) -> str:
    """Build a complete report document from durable PostgreSQL rows."""
    report = {
        "invoice_id": str(invoice.invoice_id),
        "invoice_number": invoice.invoice_number,
        "vendor_name": invoice.vendor_name,
        "po_number": invoice.po_number,
        "invoice_date": (
            invoice.invoice_date.isoformat()
            if invoice.invoice_date else None
        ),
        "currency": invoice.currency,
        "subtotal": str(invoice.subtotal) if invoice.subtotal is not None else None,
        "tax_amount": str(invoice.tax_amount) if invoice.tax_amount is not None else None,
        "total_amount": str(invoice.total_amount) if invoice.total_amount is not None else None,
        "source_language": invoice.source_language,
        "translation_confidence": (
            str(invoice.translation_confidence)
            if invoice.translation_confidence is not None else None
        ),
        "validation_status": invoice.validation_status,
        "recommendation": invoice.recommendation,
        "line_items": [
            {
                "line_number": item.line_number,
                "item_code": item.item_code,
                "description": item.description,
                "quantity": str(item.quantity) if item.quantity is not None else None,
                "unit_price": str(item.unit_price) if item.unit_price is not None else None,
                "line_total": str(item.line_total) if item.line_total is not None else None,
            }
            for item in invoice.line_items
        ],
        "discrepancies": [
            {
                "field_name": item.field_name,
                "invoice_value": item.invoice_value,
                "erp_value": item.erp_value,
                "deviation_pct": (
                    str(item.deviation_pct)
                    if item.deviation_pct is not None else None
                ),
                "severity": item.severity,
            }
            for item in invoice.discrepancies
        ],
    }
    return json.dumps(report, ensure_ascii=False, default=str, indent=2)


def rebuild_qdrant_from_postgres() -> dict[str, int]:
    """Recreate Qdrant entirely from the durable PostgreSQL audit trail."""
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from app.connections.postgres_config import SessionLocal
    from app.database.models import InvoiceAudit

    with _rebuild_lock:
        with SessionLocal() as session:
            invoices = session.scalars(
                select(InvoiceAudit)
                .options(selectinload(InvoiceAudit.line_items))
                .options(selectinload(InvoiceAudit.discrepancies))
                .order_by(InvoiceAudit.processed_at)
            ).all()

            recreate_collection()

            invoice_chunks = 0
            report_chunks = 0

            for invoice in invoices:
                invoice_text = (
                    invoice.translated_text
                    or invoice.raw_extracted_text
                    or ""
                )
                result = index_invoice_documents(
                    invoice_id=str(invoice.invoice_id),
                    translated_invoice_text=invoice_text,
                    report_text=_database_report(invoice),
                    vendor=invoice.vendor_name,
                    language=invoice.source_language,
                )
                invoice_chunks += result["invoice_chunks"]
                report_chunks += result["report_chunks"]

        return {
            "invoices_indexed": len(invoices),
            "invoice_chunks": invoice_chunks,
            "report_chunks": report_chunks,
        }
