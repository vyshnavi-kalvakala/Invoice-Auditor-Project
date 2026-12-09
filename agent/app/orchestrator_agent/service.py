"""Policy-checked capability execution for invoice ingestion."""

import logging
import os
import time
from functools import lru_cache
from typing import Any

from app.contracts.a2a import AgentRequest
from app.contracts.business_validation import BusinessValidationRequest, BusinessValidationResult
from app.contracts.extraction import ExtractionRequest, ExtractionResult
from app.contracts.reporting import ReportingRequest
from app.contracts.structuring import StructuringRequest, StructuringResult
from app.contracts.translation import TranslationRequest, TranslationResult
from app.guardrails.policy import scan_untrusted_text
from app.ingestion.files import prepare_invoice
from app.observability import observed_span
from app.orchestrator_agent.a2a_client import A2AInputRequired, ExtractorA2AClient
from app.orchestrator_agent.business_validation_client import BusinessValidationA2AClient
from app.orchestrator_agent.reporting_client import ReportingA2AClient
from app.orchestrator_agent.structuring_client import StructuringA2AClient
from app.orchestrator_agent.translator_client import TranslatorA2AClient
from app.orchestrator_agent.workflow import WorkflowPaused, WorkflowPolicy, WorkflowPolicyError
from app.rag_agent.a2a_client import RagA2AClient

logger = logging.getLogger("orchestrator")


class OrchestrationError(RuntimeError):
    """Raised when a specialist agent cannot complete its task."""


class MainOrchestrator:
    """Execute capabilities only when their input dependencies are satisfied."""

    def __init__(
        self,
        extractor=None,
        downstream_graph=None,
        translator=None,
        structurer=None,
        validator=None,
        reporter=None,
        rag=None,
        human_audit=None,
        registry=None,
        policy=None,
    ):
        self.extractor = extractor or ExtractorA2AClient()
        self.translator = translator or TranslatorA2AClient()
        self.structurer = structurer or StructuringA2AClient()
        self.validator = validator or BusinessValidationA2AClient()
        self.reporter = reporter or ReportingA2AClient()
        self.rag = rag or RagA2AClient()
        self.human_audit = human_audit or self._human_audit_client()
        self.downstream_graph = downstream_graph
        self.registry = registry
        self.policy = policy or WorkflowPolicy.load(os.getenv("INVOICE_WORKFLOW_PATH"))

    @staticmethod
    def _human_audit_client():
        # Imported lazily: the human audit package imports this module.
        from app.humanaudit.a2a_client import HumanAuditA2AClient

        return HumanAuditA2AClient()

    def invoke(self, state: dict[str, Any]) -> dict[str, Any]:
        """Run the configured policy without an LLM, for trusted programmatic callers."""
        session_id = str(state.get("thread_id") or state.get("file_checksum") or "") or None
        with observed_span(
            "invoice-pipeline", session_id=session_id, tags=["pipeline", "orchestrator"],
            file_path=state.get("file_path"),
        ):
            run = self.start(state)
            while not self.policy.complete(run["completed"]):
                eligible = self.policy.eligible(run["completed"])
                if not eligible:
                    raise WorkflowPolicyError("Workflow cannot make progress")
                capability = eligible[0]
                agent_id = None
                if self.registry and capability != "invoice_persistence":
                    agent_id = self.registry.discover(capability)[0]["agent_id"]
                self.execute_step(run, capability, agent_id)
            return run["state"]

    def start(self, state):
        prepared = {**state, **prepare_invoice(state)}
        return {
            "state": prepared,
            "completed": [],
            "artifacts": {},
            "decisions": 0,
            "failed": False,
            "workflow_name": self.policy.name,
            "workflow_version": self.policy.version,
            "started_at": time.time(),
            "trace": [],
        }

    def execute_step(self, run, capability, agent_id=None):
        if run["failed"]:
            raise WorkflowPolicyError("Workflow is stopped after a failed execution")
        if (run["workflow_name"], run["workflow_version"]) != (self.policy.name, self.policy.version):
            raise WorkflowPolicyError("Workflow policy changed during execution")
        run["decisions"] += 1
        if run["decisions"] > self.policy.max_decisions:
            run["failed"] = True
            raise WorkflowPolicyError("Workflow decision limit exceeded")
        if time.time() - run.get("started_at", time.time()) > self.policy.deadline_seconds:
            run["failed"] = True
            raise WorkflowPolicyError("Workflow deadline exceeded")
        self.policy.authorize(capability, run["completed"])
        step = f"step {len(run['completed']) + 1}/{len(self.policy.steps)}"
        target = f"{agent_id}-agent" if agent_id and agent_id != "local" else "local service"
        logger.info("Decision: call %s for %s (%s)", target, capability, step)
        try:
            with observed_span(f"step:{capability}", agent_id=agent_id or "local"):
                result = self._dispatch(run, capability, agent_id)
        except (WorkflowPaused, A2AInputRequired) as paused:
            logger.warning("Paused: %s needs input before %s can continue", target, capability)
            run["paused"] = True
            raise WorkflowPaused(capability) from paused
        except Exception as error:
            logger.error("Failed: %s for %s (%s)", target, capability, type(error).__name__)
            run["failed"] = True
            raise
        logger.info("Done: %s completed %s", target, capability)
        run["paused"] = False
        run["completed"].append(capability)
        run["trace"].append({"capability": capability, "agent_id": agent_id or "local", "status": "completed"})
        run["state"]["workflow_trace"] = list(run["trace"])
        return result

    def _dispatch(self, run, capability, agent_id):
        state = run["state"]
        artifacts = run["artifacts"]
        metadata = state.get("metadata") or {}
        invoice_id = metadata.get("invoice_id")
        invoice_id = str(invoice_id) if invoice_id is not None else None
        thread_id = str(state.get("thread_id") or state["file_checksum"])
        client = None
        if capability != "invoice_persistence" and self.registry is not None:
            binding = self.registry.resolve(capability, agent_id)
            client_type = {
                "invoice_extraction": ExtractorA2AClient,
                "invoice_translation": TranslatorA2AClient,
                "invoice_structuring": StructuringA2AClient,
                "business_validation": BusinessValidationA2AClient,
                "audit_reporting": ReportingA2AClient,
            }[capability]
            client = client_type(endpoint=binding.endpoint, attempts=self.policy.max_attempts)

        def artifact(name, model):
            return model.model_validate(artifacts[name])

        if capability == "invoice_extraction":
            result = self.extract_invoice(state, thread_id, invoice_id, client)
            flags = scan_untrusted_text(result.raw_text)
            if flags:
                state["guardrail_flags"] = flags
        elif capability == "invoice_translation":
            result = self.translate_invoice(
                artifact("invoice_extraction", ExtractionResult).raw_text, thread_id, invoice_id, client,
            )
            state["was_translated"] = result.translation_was_performed
        elif capability == "invoice_structuring":
            result = self.structure_invoice(
                artifact("invoice_translation", TranslationResult).translated_text,
                metadata, thread_id, invoice_id, client,
            )
        elif capability == "business_validation":
            result = self.validate_invoice(
                artifact("invoice_structuring", StructuringResult).invoice_data,
                thread_id, invoice_id, client,
            )
            state["human_review_required"] = result.recommendation == "manual_review" or bool(result.discrepancies)
            if state["human_review_required"]:
                result = result.model_copy(update={
                    "recommendation": "manual_review",
                    "validation_result": {**result.validation_result, "recommendation": "manual_review"},
                })
            state["approval_status"] = (
                "pending_review" if state["human_review_required"] else result.recommendation
            )
        elif capability == "audit_reporting":
            result = self.report_invoice(
                prepared=state,
                extraction=artifact("invoice_extraction", ExtractionResult),
                translation=artifact("invoice_translation", TranslationResult),
                structuring=artifact("invoice_structuring", StructuringResult),
                validation=artifact("business_validation", BusinessValidationResult),
                thread_id=thread_id, invoice_id=invoice_id, client=client,
            )
        elif capability == "invoice_persistence":
            if self.downstream_graph is None:
                from app.reporting_agent.persistence import PersistAndIndex

                self.downstream_graph = PersistAndIndex()
            if state.get("human_review_required"):
                state["recommendation"] = "manual_review"
            state.update(self.downstream_graph.invoke(state))
            return {"persisted": True, "human_review_required": state.get("human_review_required", False)}
        else:
            raise WorkflowPolicyError("Unsupported capability")
        serialized = result.model_dump(mode="json", by_alias=True)
        artifacts[capability] = serialized
        protected_inputs = {"file_path", "file_checksum", "metadata_path", "metadata", "thread_id"}
        state.update({key: value for key, value in serialized.items() if key not in protected_inputs})
        return serialized

    def extract_invoice(self, prepared, thread_id, invoice_id, client=None):
        request = AgentRequest[ExtractionRequest](
            thread_id=thread_id,
            invoice_id=invoice_id,
            requesting_agent="main_orchestrator",
            payload=ExtractionRequest(
                file_path=prepared["file_path"],
                file_checksum=prepared["file_checksum"],
                metadata_path=prepared.get("metadata_path"),
            ),
        )
        response = (client or self.extractor).extract(request)
        return self.get_completed_result("Extractor Agent", response)

    def translate_invoice(self, raw_text, thread_id, invoice_id, client=None):
        request = AgentRequest[TranslationRequest](
            thread_id=thread_id,
            invoice_id=invoice_id,
            requesting_agent="main_orchestrator",
            payload=TranslationRequest(raw_text=raw_text),
        )
        response = (client or self.translator).translate(request)
        return self.get_completed_result("Translator Agent", response)

    def structure_invoice(self, text, metadata, thread_id, invoice_id, client=None):
        request = AgentRequest[StructuringRequest](
            thread_id=thread_id,
            invoice_id=invoice_id,
            requesting_agent="main_orchestrator",
            payload=StructuringRequest(text=text, metadata=metadata),
        )
        response = (client or self.structurer).structure(request)
        return self.get_completed_result("Structuring Agent", response)

    def validate_invoice(self, invoice_data, thread_id, invoice_id, client=None):
        request = AgentRequest[BusinessValidationRequest](
            thread_id=thread_id,
            invoice_id=invoice_id,
            requesting_agent="main_orchestrator",
            payload=BusinessValidationRequest(invoice_data=invoice_data),
        )
        response = (client or self.validator).validate(request)
        return self.get_completed_result("Business Validation Agent", response)

    def report_invoice(
        self,
        *,
        prepared,
        extraction,
        translation,
        structuring,
        validation,
        thread_id,
        invoice_id,
        client=None,
    ):
        request = AgentRequest[ReportingRequest](
            thread_id=thread_id,
            invoice_id=invoice_id,
            requesting_agent="main_orchestrator",
            payload=ReportingRequest(
                file_path=prepared["file_path"],
                file_checksum=prepared["file_checksum"],
                metadata_path=prepared.get("metadata_path"),
                invoice_data=structuring.invoice_data,
                source_language=translation.source_language,
                translation_confidence=translation.translation_confidence,
                translation_was_performed=translation.translation_was_performed,
                extraction_method=extraction.extraction_method,
                metadata_conflicts=structuring.metadata_conflicts,
                validation=validation,
            ),
        )
        response = (client or self.reporter).report(request)
        return self.get_completed_result("Reporting Agent", response)

    def answer_query(self, request):
        """Delegate a question about processed invoices to the RAG Agent."""
        logger.info("Decision: call rag-agent to answer a query")
        return self.rag.send(request.model_copy(update={"requesting_agent": "main_orchestrator"}))

    def review_invoice(self, request):
        """Delegate an authorized human correction to the Human Audit Agent."""
        logger.info("Decision: call human-audit-agent for review of invoice %s", request.payload.invoice_id)
        return self.human_audit.send(request.model_copy(update={"requesting_agent": "main_orchestrator"}))

    @staticmethod
    def get_completed_result(agent_name, response):
        """Return a successful result or raise one consistent error."""
        if response.status == "completed" and response.result is not None:
            return response.result

        if response.status in {"input_required", "auth_required"}:
            raise WorkflowPaused(agent_name)
        error_codes = ", ".join(error.code for error in response.errors)
        reason = error_codes or response.status
        raise OrchestrationError(f"{agent_name} failed: {reason}")


def build_main_orchestrator() -> MainOrchestrator:
    return MainOrchestrator(registry=shared_agent_registry())


@lru_cache(maxsize=1)
def shared_agent_registry():
    from app.orchestrator_agent.registry import AgentRegistry

    return AgentRegistry()
