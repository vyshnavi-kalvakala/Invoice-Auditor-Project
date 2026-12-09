"""Deterministic human review workflow using the existing A2A specialists."""

import logging
from typing import Any
from uuid import uuid4

from app.contracts.a2a import AgentRequest
from app.contracts.business_validation import BusinessValidationRequest, BusinessValidationResult
from app.contracts.invoice import InvoiceLineItem, StructuredInvoice
from app.contracts.reporting import ReportingRequest
from app.observability import observed_span, update_span_output
from app.orchestrator_agent.business_validation_client import BusinessValidationA2AClient
from app.orchestrator_agent.reporting_client import ReportingA2AClient
from app.orchestrator_agent.service import MainOrchestrator


class HumanAuditCoordinator:
    def __init__(self, validator=None, reporter=None, nodes=None):
        self.validator = validator or BusinessValidationA2AClient()
        self.reporter = reporter or ReportingA2AClient()
        self.nodes = nodes

    def invoke(self, state: dict[str, Any]) -> dict[str, Any]:
        state = self.prepare(state)
        with observed_span(
            "human-audit-review", session_id=str(state["thread_id"]),
            tags=["human-audit"], revalidate=state.get("revalidate", False), input=state,
        ) as span:
            result = self._review(state)
            update_span_output(span, result)
            return result

    def _review(self, state: dict[str, Any]) -> dict[str, Any]:
        state = self.run_node("load_invoice", state)
        state = self.run_node("save_feedback", state)
        if state.get("feedback_recorded") is not True:
            raise RuntimeError("Feedback storage was not confirmed")
        if not state.get("revalidate", False):
            return state
        state = self.run_node("apply_corrections", state)
        state = self.validate_invoice(state)
        state = self.generate_report(state)
        state = self.run_node("persist_review", state)
        return self.refresh_index(state)

    @staticmethod
    def prepare(state):
        return {
            **state,
            "thread_id": state.get("thread_id") or str(uuid4()),
            "correlation_id": state.get("correlation_id") or str(uuid4()),
            "index_status": "not_requested",
        }

    def run_node(self, name, state):
        with observed_span(f"human-audit:{name}", input=state) as span:
            result = self._run_node(name, state)
            update_span_output(span, result)
            return result

    def _run_node(self, name, state):
        if self.nodes is None:
            from app.humanaudit.mcp_client import call_human_audit_tool_sync

            result = call_human_audit_tool_sync(name, state)
        else:
            result = self.nodes[name](state)
        if not isinstance(result, dict):
            raise TypeError(f"{name} must return a dictionary")
        merged = {**state, **result}
        if name == "persist_review" and merged.get("review_persisted") is not True:
            raise RuntimeError("Review persistence was not confirmed")
        return merged

    @staticmethod
    def structured_invoice(state):
        corrected = state["corrected_invoice"]
        invoice = {
            key: value for key, value in corrected.items()
            if key in StructuredInvoice.model_fields and key != "line_items"
        }
        invoice["line_items"] = [
            {key: value for key, value in item.items() if key in InvoiceLineItem.model_fields}
            for item in corrected.get("line_items", [])
        ]
        return StructuredInvoice.model_validate(invoice)

    @staticmethod
    def request(state, payload):
        return AgentRequest[type(payload)](
            thread_id=state["thread_id"],
            correlation_id=state["correlation_id"],
            invoice_id=state["invoice_id"],
            requesting_agent="human_audit_agent",
            payload=payload,
        )

    def validate_invoice(self, state):
        request = self.request(state, BusinessValidationRequest(
            invoice_data=self.structured_invoice(state),
        ))
        response = self.validator.validate(request)
        result = MainOrchestrator.get_completed_result("Business Validation Agent", response)
        return {**state, **result.model_dump(mode="json", by_alias=True)}

    def generate_report(self, state):
        metadata = state.get("original_ingestion_state") or {}
        validation = BusinessValidationResult.model_validate({
            field.alias or name: state[field.alias or name]
            for name, field in BusinessValidationResult.model_fields.items()
            if (field.alias or name) in state
        })
        payload = ReportingRequest(
            file_path=metadata.get("file_path") or state.get("file_path"),
            file_checksum=metadata.get("file_checksum") or state.get("file_checksum"),
            invoice_data=self.structured_invoice(state),
            source_language=metadata.get("source_language") or "unknown",
            translation_confidence=metadata.get("translation_confidence", 0.0),
            translation_was_performed=bool(metadata.get(
                "translation_was_performed",
                metadata.get("source_language") not in (None, "en", "unknown")
                and bool(metadata.get("translated_text"))
                and metadata.get("translated_text") != metadata.get("raw_extracted_text"),
            )),
            extraction_method=metadata.get("extraction_method") or "unknown",
            validation=validation,
        )
        response = self.reporter.report(self.request(state, payload))
        result = MainOrchestrator.get_completed_result("Reporting Agent", response)
        return {**state, **result.model_dump(mode="json")}

    def refresh_index(self, state):
        try:
            result = self.run_node("refresh_index", state)
            if result.get("refresh_index") is not True:
                raise RuntimeError("Index refresh was not confirmed")
            return {**result, "index_status": "success", "index_error": None}
        except Exception:
            logging.getLogger(__name__).exception(
                "Review persisted but index refresh failed for invoice %s", state["invoice_id"],
            )
            return {
                **state,
                "index_status": "failed",
                "index_error": "Review saved, but the search index could not be refreshed.",
                "refresh_index": False,
            }