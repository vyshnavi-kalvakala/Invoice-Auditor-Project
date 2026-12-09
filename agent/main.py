import logging
import os
import uuid
import threading
import requests
from typing import Any
from contextlib import AsyncExitStack, asynccontextmanager
from fastapi import FastAPI,Depends,HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session,joinedload
from app.connections.postgres_config import engine,SessionLocal,Base
from app.database.models import InvoiceAudit,InvoiceLineItem,Discrepancy,HumanFeedback
from app.ingestion.monitor import run_monitor
from app.connections.health import (
    check_dependencies,
    dependencies_ready,
    wait_for_dependencies,
)
from app.rag.index_documents import rebuild_qdrant_from_postgres
from app.contracts.rag import RagQueryRequest, RagQueryResult
from app.rag_agent.a2a_client import GuardrailBlocked
from app.orchestrator_agent.orchestrator_client import (
    build_human_audit_client_via_orchestrator,
    build_rag_client_via_orchestrator,
)
from app.observability import init_observability, flush_observability
from app.security.internal_auth import InternalAuthMiddleware, require_internal_token
from app.contracts.human_audit import HumanAuditRequest, HumanCorrections
from app.agent_ports import AGENT_PORTS
from app.logging_setup import configure_logging
from app.orchestrator_agent.agent import orchestrator_a2a_app
from sqlalchemy import select, distinct, func
from sqlalchemy.orm import selectinload



configure_logging()

@asynccontextmanager
async def lifespan(app:FastAPI):
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(
            orchestrator_a2a_app.router.lifespan_context(orchestrator_a2a_app)
        )
        # to_a2a adds its routes during its lifespan, so copy them only now.
        app.router.routes.extend(orchestrator_a2a_app.routes)
        wait_for_dependencies()
        init_observability()

        Base.metadata.create_all(
            bind=engine,
            tables=[
                InvoiceAudit.__table__,
                InvoiceLineItem.__table__,
                Discrepancy.__table__,
                HumanFeedback.__table__

            ],
        )

        monitor_thread = threading.Thread(
            target=run_monitor,
            name="invoice-file-monitor",
            daemon=True,
        )
        monitor_thread.start()
        app.state.monitor_thread = monitor_thread

        logging.info("Invoice folder monitoring started.")

        yield

        flush_observability()
        logging.info("FastAPI application shutting down.")


require_internal_token()

app=FastAPI(
    title="AI Invoice Auditor Agent",
    description="API for retrieving Invoices and working with agent over User Query",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(InternalAuthMiddleware)


@app.get("/health/live")
def liveness():
    """Confirm that the API process is alive."""
    return {"status": "alive"}


@app.get("/health")
@app.get("/health/ready")
def readiness():
    """Confirm dependencies and the invoice monitor are operational."""
    checks = check_dependencies()
    monitor_thread = getattr(app.state, "monitor_thread", None)
    monitor_ready = bool(
        monitor_thread is not None and monitor_thread.is_alive()
    )
    checks["invoice-monitor"] = {
        "status": "ok" if monitor_ready else "error",
    }
    for name, port in AGENT_PORTS.items():
        try:
            requests.get(f"http://127.0.0.1:{port}/health/live", timeout=2).raise_for_status()
            checks[f"agent-{name}"] = {"status": "ok"}
        except requests.RequestException:
            checks[f"agent-{name}"] = {"status": "error"}

    if not dependencies_ready(checks):
        raise HTTPException(
            status_code=503,
            detail={
                "status": "not_ready",
                "checks": checks,
            },
        )

    return {
        "status": "ready",
        "checks": checks,
    }


@app.post("/rag/rebuild")
def rebuild_rag_index():
    """Rebuild the derived Qdrant index from PostgreSQL audit data."""
    try:
        return {
            "status": "rebuilt",
            **rebuild_qdrant_from_postgres(),
        }
    except Exception:
        logging.exception("Qdrant rebuild from PostgreSQL failed")
        raise HTTPException(
            status_code=500,
            detail="Qdrant rebuild from PostgreSQL failed",
        )

def get_db():
    db=SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.get("/list_invoices")
def get_invoices(
    db: Session = Depends(get_db),
):
    invoices = db.query(InvoiceAudit).all()

    if not invoices:
        raise HTTPException(
            status_code=404,
            detail="No invoices found",
        )
    return [
        {
            "invoice_id": str(invoice.invoice_id),
            "invoice_number": invoice.invoice_number,
            "vendor_name": invoice.vendor_name,
            "po_number" : invoice.po_number,
            "invoice_date": (invoice.invoice_date.isoformat() if invoice.invoice_date else None),
            "currency": invoice.currency,
            "total_amount": (float(invoice.total_amount) if invoice.total_amount is not None else None),
            "validation_status": invoice.validation_status,
            "recommendation": invoice.recommendation
        }
        for invoice in invoices
    ]

@app.get("/invoice_ids")
def get_invoice_ids(
    db: Session = Depends(get_db),
):
    try:
        invoice_ids = db.query(InvoiceAudit.invoice_id).all()

        invoice_id_list = [row[0] for row in invoice_ids]

        if not invoice_id_list:
            raise HTTPException(
                status_code=404,
                detail="No invoice ID's found",
            )
        return { "invoice_ids": [str(invoice_id) for invoice_id in invoice_id_list]}

    except HTTPException:
        raise

    except Exception as e:
        logging.exception("Failed to fetch invoice IDS")

        raise HTTPException(status_code=500,detail="Failed to fetch invoice IDS")



class AgentPayload(BaseModel):
    query: str
    invoice_id: str | None = None

@app.post("/agent_query")
def rag_agent_query(
    payload: AgentPayload,
):
    try:
        request = RagQueryRequest(query=payload.query, invoice_id=payload.invoice_id)
    except ValidationError:
        raise HTTPException(status_code=422, detail="Invalid query")

    try:
        result = build_rag_client_via_orchestrator().query(request)
    except GuardrailBlocked as blocked:
        return RagQueryResult(
            answer=(
                "I can only answer questions about your processed invoices and their audit reports. "
                "I can't help with that request."
            ),
            guardrail_flags=[f"input_blocked:{reason}" for reason in blocked.reasons],
        ).model_dump()
    except Exception:
        logging.exception("RAG agent query failed")
        raise HTTPException(status_code=500, detail="Agent query failed")

    return result.model_dump()


@app.get("/invoice_details/{invoice_id}")
def get_invoices(
    invoice_id : str,
    db: Session = Depends(get_db),
):
       
    invoice = db.execute(
        select(InvoiceAudit)
        .options(selectinload(InvoiceAudit.line_items))
        .options(selectinload(InvoiceAudit.discrepancies))
        .options(selectinload(InvoiceAudit.feedback))
        .where(InvoiceAudit.invoice_id == invoice_id)
    ).scalar_one_or_none()

    if not invoice:
        raise HTTPException(
            status_code=404,
            detail=f"No invoice found for ID: {invoice_id}",
        )

    invoice_data = {
        "invoice_id": str(invoice.invoice_id),
        "invoice_number": invoice.invoice_number,
        "vendor_name": invoice.vendor_name,
        "po_number": invoice.po_number,
        "invoice_date": (invoice.invoice_date.isoformat() if invoice.invoice_date else None),
        "currency": invoice.currency,
        "subtotal": (str(invoice.subtotal) if invoice.subtotal else None),
        "tax_amount": (str(invoice.tax_amount) if invoice.tax_amount else None),
        "total_amount": (str(invoice.total_amount) if invoice.total_amount is not None else None),
        "validation_status": invoice.validation_status,
        "recommendation": invoice.recommendation,
        "line_items": [
            {
                "line_item_id": str(item.id),
                "line_number": item.line_number,
                "item_code": item.item_code,
                "description": item.description,
                "quantity": (str(item.quantity) if item.quantity else None),
                "unit_price": (str(item.unit_price) if item.unit_price else None),
                "line_total": (str(item.line_total) if item.line_total else None),
            }
            for item in invoice.line_items
        ],
        
        "discrepancies": [
            {
                "discrepancy_id": discrepancy.id,
                "field_name": discrepancy.field_name,
                "invoice_value": discrepancy.invoice_value,
                "erp_value": discrepancy.erp_value,
                "deviation_pct": (str(discrepancy.deviation_pct) if discrepancy.deviation_pct else None),
                "severity": discrepancy.severity,
                "detected_at": (discrepancy.detected_at.isoformat() if discrepancy.detected_at else None),
            }
            for discrepancy in invoice.discrepancies
        ],
        "human_feedback": [
            {
                "feedback_id": feedback.id,
                "field_name": feedback.field_name,
                "original_value": feedback.original_value,
                "corrected_value": feedback.corrected_value,
                "corrected_by": feedback.corrected_by,
                "corrected_at": (feedback.corrected_at.isoformat() if feedback.corrected_at else None),
                "revalidated": feedback.revalidated,
            }
            for feedback in invoice.feedback
        ]
    }
    return {"invoice_data": invoice_data}


@app.get("/dashboard_summary")
def get_dashboard_summary(
    db: Session = Depends(get_db),
):
    try:
        total_invoices = db.query(func.count(InvoiceAudit.invoice_id)).scalar() or 0
        passed_invoices = (
            db.query(func.count(InvoiceAudit.invoice_id))
            .filter(InvoiceAudit.recommendation == "approve")
            .scalar() or 0
        )
        manual_review_invoices = (
            db.query(func.count(InvoiceAudit.invoice_id))
            .filter(InvoiceAudit.recommendation == "manual_review")
            .scalar() or 0
        )
        failed_invoices = (
            db.query(func.count(InvoiceAudit.invoice_id))
            .filter(InvoiceAudit.recommendation == "reject")
            .scalar() or 0
        )

        return {
            "total_invoices": total_invoices,
            "passed_invoices": passed_invoices,
            "failed_invoices": failed_invoices,
            "manual_review_invoices": manual_review_invoices,
        }

    except Exception:
        logging.exception("Failed to fetch dashboard summary")

        raise HTTPException(status_code=500,detail="Failed to fetch dashboard summary")


@app.get("/discrepancy_invoice_ids")
def get_discrepancy_invoice_ids(
    db: Session = Depends(get_db),
):
    try:
        invoice_ids = (
            db.query(distinct(InvoiceAudit.invoice_id))
            .filter(InvoiceAudit.recommendation == "manual_review")
            .all()
        )

        invoice_id_list = [row[0] for row in invoice_ids]

        if not invoice_id_list:
            raise HTTPException(
                status_code=404,
                detail="No invoice ID's found",
            )
        return { "discrepancy_ids": [str(invoice_id) for invoice_id in invoice_id_list]}

    except HTTPException:
        raise

    except Exception as e:
        logging.exception("Failed to fetch discrepancy invoice IDS")

        raise HTTPException(status_code=500,detail="Failed to fetch discrepancy invoice IDS")


class HumanReviewRequest(BaseModel):
    corrections: HumanCorrections
    corrected_by: str = Field(min_length=1, max_length=128)
    revalidate: bool = True


@app.post("/human_review/{invoice_id}")
def human_review(
    invoice_id: str,
    payload: HumanReviewRequest,
):
    reviewer = payload.corrected_by.strip()

    if not reviewer:
        raise HTTPException(
            status_code=400,
            detail="Reviewer name is required.",
        )

    invoice_corrections = payload.corrections.invoice_fields

    line_item_corrections = [
        {
            "line_item_id": item.line_item_id,
            "changes": item.changes,
        }
        for item in payload.corrections.line_items
    ]

    if not invoice_corrections and not line_item_corrections:
        raise HTTPException(
            status_code=400,
            detail="No corrections were submitted.",
        )

    corrections = {
        "invoice_fields": invoice_corrections,
        "line_items": line_item_corrections,
    }

    try:
        result = build_human_audit_client_via_orchestrator().review(HumanAuditRequest(
            invoice_id=invoice_id,
            corrected_by=reviewer,
            corrections=HumanCorrections.model_validate(corrections),
            revalidate=payload.revalidate,
        ))
        if not result.feedback_recorded or (payload.revalidate and not result.review_persisted):
            raise HTTPException(status_code=500, detail="Human Audit did not confirm review storage.")
        message = (
            "Corrections saved and invoice revalidated."
            if payload.revalidate else "Feedback recorded without revalidation."
        )
        if result.index_status == "failed":
            message = "Corrections saved and invoice revalidated, but search index refresh failed."
        return {**result.model_dump(mode="json"), "message": message}

    except HTTPException:
        raise

    except Exception:
        logging.exception(
            "Human Audit Agent failed for invoice %s",
            invoice_id,
        )

        raise HTTPException(
            status_code=500,
            detail="Human review processing failed. Feedback may already be saved; check before resubmitting.",
        )

