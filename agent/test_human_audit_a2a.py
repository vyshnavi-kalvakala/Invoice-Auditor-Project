import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from pydantic import ValidationError

from app.contracts.a2a import AgentResponse
from app.contracts.business_validation import BusinessValidationResult
from app.contracts.errors import AgentError
from app.contracts.human_audit import HumanAuditRequest, HumanAuditResult
from app.contracts.reporting import ReportingRequest, ReportingResult
from app.humanaudit.a2a_client import HumanAuditA2AClient
from app.humanaudit.agent_service import process_human_audit_message
from app.humanaudit.service import HumanAuditCoordinator
from app.reporting_agent.mcp_tool_server.tools.generate_report import generate_report


class HumanAuditCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.original = {
            "invoice_id": "invoice-1", "invoice_no": "INV-1",
            "invoice_number": "INV-1", "vendor_name": "Vendor",
            "line_items": [{"line_item_id": 42, "quantity": "2"}],
        }
        self.metadata = {
            "file_path": "/data/invoice.pdf", "file_checksum": "a" * 64,
            "source_language": "en", "translation_confidence": 0.99,
            "extraction_method": "pdf",
        }

        def node(name, output):
            def execute(state):
                self.calls.append(name)
                return deepcopy(output)
            return Mock(side_effect=execute)

        self.nodes = {
            "load_invoice": node("load", {
                "original_invoice": self.original,
                "original_ingestion_state": self.metadata,
            }),
            "save_feedback": node("feedback", {"feedback_recorded": True, "feedback_ids": [1]}),
            "apply_corrections": node("apply", {"corrected_invoice": self.original}),
            "persist_review": node("persist", {"review_persisted": True}),
            "refresh_index": node("index", {"refresh_index": True}),
        }
        self.validator = Mock()
        self.reporter = Mock()

        def validate(request):
            self.calls.append("validate")
            return AgentResponse[BusinessValidationResult](
                task_id=request.task_id, correlation_id=request.correlation_id,
                status="completed", result=BusinessValidationResult(
                    validation_status="failed", recommendation="reject",
                ),
            )

        def report(request):
            self.calls.append("report")
            return AgentResponse[ReportingResult](
                task_id=request.task_id, correlation_id=request.correlation_id,
                status="completed", result=ReportingResult(
                    report={"status": "failed"}, report_json_path="review.json",
                    report_html_path="review.html",
                ),
            )

        self.validator.validate.side_effect = validate
        self.reporter.report.side_effect = report
        self.coordinator = HumanAuditCoordinator(self.validator, self.reporter, self.nodes)
        self.state = {
            "invoice_id": "invoice-1", "corrected_by": "auditor",
            "corrections": {"invoice_fields": {"subtotal": "not a number"}},
            "revalidate": True, "thread_id": "review-1", "correlation_id": "correlation-1",
        }

    def test_feedback_only_does_not_apply_or_validate_corrections(self):
        result = self.coordinator.invoke({**self.state, "revalidate": False})
        self.assertEqual(self.calls, ["load", "feedback"])
        self.assertEqual(result["index_status"], "not_requested")
        self.validator.validate.assert_not_called()
        self.reporter.report.assert_not_called()

    def test_revalidation_delegates_and_preserves_database_line_ids(self):
        result = self.coordinator.invoke(self.state)
        self.assertEqual(self.calls, ["load", "feedback", "apply", "validate", "report", "persist", "index"])
        self.assertEqual(result["corrected_invoice"]["line_items"][0]["line_item_id"], 42)
        request = self.validator.validate.call_args.args[0]
        self.assertEqual(request.correlation_id, "correlation-1")
        self.assertEqual(request.requesting_agent, "human_audit_agent")
        report = self.reporter.report.call_args.args[0]
        self.assertEqual(report.payload.validation.validation_status, "failed")
        self.assertEqual(report.payload.file_path, self.metadata["file_path"])
        self.assertIsNone(report.payload.report_revision)
        self.assertTrue(result["review_persisted"])
        self.assertEqual(result["index_status"], "success")

    def test_specialist_failure_stops_before_persistence(self):
        self.validator.validate.side_effect = None
        self.validator.validate.return_value = AgentResponse[BusinessValidationResult](
            task_id="task", correlation_id="correlation-1", status="failed",
            errors=[AgentError(code="UNAVAILABLE", message="Unavailable")],
        )
        with self.assertRaises(RuntimeError):
            self.coordinator.invoke(self.state)
        self.nodes["persist_review"].assert_not_called()
        self.reporter.report.assert_not_called()

    def test_index_failure_retains_committed_review(self):
        self.nodes["refresh_index"].side_effect = RuntimeError("Qdrant unavailable")
        result = self.coordinator.invoke(self.state)
        self.assertTrue(result["review_persisted"])
        self.assertEqual(result["index_status"], "failed")

    def test_unconfirmed_persistence_does_not_refresh_index(self):
        self.nodes["persist_review"].side_effect = None
        self.nodes["persist_review"].return_value = {"review_persisted": False}
        with self.assertRaises(RuntimeError):
            self.coordinator.invoke(self.state)
        self.nodes["refresh_index"].assert_not_called()


    def test_reporting_failure_does_not_persist_or_refresh(self):
        self.reporter.report.side_effect = RuntimeError("Reporter unavailable")
        with self.assertRaises(RuntimeError):
            self.coordinator.invoke(self.state)
        self.nodes["persist_review"].assert_not_called()
        self.nodes["refresh_index"].assert_not_called()

    def test_invalid_correction_stops_after_feedback_and_branch(self):
        self.nodes["apply_corrections"].side_effect = ValueError("Invalid numeric value")
        with self.assertRaises(ValueError):
            self.coordinator.invoke(self.state)
        self.assertEqual(self.calls, ["load", "feedback"])
        self.validator.validate.assert_not_called()

    def test_feedback_must_be_confirmed(self):
        self.nodes["save_feedback"].side_effect = None
        self.nodes["save_feedback"].return_value = {"feedback_recorded": False}
        with self.assertRaises(RuntimeError):
            self.coordinator.invoke({**self.state, "revalidate": False})
        self.nodes["apply_corrections"].assert_not_called()


class HumanAuditBoundaryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.payload = HumanAuditRequest(
            invoice_id="invoice-1", corrected_by="reviewer", revalidate=False,
            corrections={"invoice_fields": {"subtotal": "not a number"}},
        )
        from app.contracts.a2a import AgentRequest

        self.request = AgentRequest[HumanAuditRequest](
            thread_id="review-1", invoice_id="invoice-1",
            requesting_agent="main_orchestrator", payload=self.payload,
        )

    async def test_feedback_only_contract_does_not_validate_numeric_values(self):
        self.assertEqual(self.payload.corrections.invoice_fields["subtotal"], "not a number")

    async def test_invalid_envelope_returns_failed_contract(self):
        with patch("app.humanaudit.agent_service.run_review") as run:
            response = await process_human_audit_message("{}")
        self.assertEqual(response.status, "failed")
        self.assertEqual(response.errors[0].code, "INVALID_AGENT_REQUEST")
        run.assert_not_called()

    async def test_non_orchestrator_caller_is_rejected(self):
        request = self.request.model_copy(update={"requesting_agent": "human_review_api"})
        with patch("app.humanaudit.agent_service.run_review") as run:
            response = await process_human_audit_message(request.model_dump_json())
        self.assertEqual(response.errors[0].code, "UNAUTHORIZED_CALLER")
        run.assert_not_called()

    async def test_orchestrator_delegates_review_as_main_orchestrator(self):
        from app.orchestrator_agent.agent_service import process_human_audit_delegation
        from app.orchestrator_agent.service import MainOrchestrator

        human_audit = Mock()
        human_audit.send.side_effect = lambda request: request
        orchestrator = MainOrchestrator(
            extractor=Mock(), translator=Mock(), structurer=Mock(), validator=Mock(),
            reporter=Mock(), rag=Mock(), human_audit=human_audit, registry=Mock(),
        )
        request = self.request.model_copy(update={"requesting_agent": "human_review_api"})
        with patch("app.orchestrator_agent.agent_service.build_main_orchestrator", return_value=orchestrator):
            sent = await process_human_audit_delegation(request.model_dump_json())
        self.assertEqual(sent.requesting_agent, "main_orchestrator")

    async def test_mismatched_invoice_id_is_rejected(self):
        request = self.request.model_copy(update={"invoice_id": "another-invoice"})
        with patch("app.humanaudit.agent_service.run_review") as run:
            response = await process_human_audit_message(request.model_dump_json())
        self.assertEqual(response.errors[0].code, "INVOICE_ID_MISMATCH")
        run.assert_not_called()

    async def test_partial_index_failure_returns_saved_review_and_warning(self):
        with patch("app.humanaudit.agent_service.run_review", return_value={
            "invoice_id": "invoice-1", "feedback_recorded": True, "feedback_ids": [1],
            "review_persisted": True, "index_status": "failed", "index_error": "Index unavailable",
        }):
            response = await process_human_audit_message(self.request.model_dump_json())
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.task_id, self.request.task_id)
        self.assertTrue(response.result.review_persisted)
        self.assertEqual(response.warnings, ["Index unavailable"])

    async def test_workflow_failure_is_not_automatically_retryable(self):
        with patch("app.humanaudit.agent_service.run_review", side_effect=RuntimeError("Failure")):
            response = await process_human_audit_message(self.request.model_dump_json())
        self.assertEqual(response.status, "failed")
        self.assertFalse(response.errors[0].retryable)

    async def test_client_uses_one_attempt_for_feedback_writes(self):
        result = HumanAuditResult(invoice_id="invoice-1", feedback_recorded=True)
        response = AgentResponse[HumanAuditResult](
            task_id="task", correlation_id="correlation", status="completed", result=result,
        )
        with patch("app.humanaudit.a2a_client.send_specialist_request", return_value=response) as send:
            actual = HumanAuditA2AClient().review(self.payload)
        self.assertEqual(actual, result)
        self.assertEqual(send.call_args.kwargs["attempts"], 1)
        self.assertEqual(send.call_args.args[0].payload, self.payload)


class ReviewReportTests(unittest.TestCase):
    def test_revalidated_report_replaces_original_report(self):
        with TemporaryDirectory() as output_dir, patch.dict("os.environ", {"REPORT_OUTPUT_DIR": output_dir}):
            state = {"file_path": "/data/invoice.pdf", "invoice_data": {"invoice_number": "INV-1"}}
            original = generate_report(state)
            review = generate_report({**state, "validation_status": "passed"})
            self.assertEqual(review["report_json_path"], original["report_json_path"])
            self.assertEqual(review["report_html_path"], original["report_html_path"])
            self.assertEqual(len(list(Path(output_dir).iterdir())), 2)
            self.assertEqual(
                json.loads(Path(review["report_json_path"]).read_text(encoding="utf-8"))["validation_status"],
                "passed",
            )

    def test_report_revision_rejects_path_separators(self):
        with self.assertRaises(ValidationError) as raised:
            ReportingRequest.model_validate({"report_revision": "../../other"})
        self.assertTrue(any(
            error["loc"] == ("report_revision",) and error["type"] == "string_pattern_mismatch"
            for error in raised.exception.errors()
        ))


if __name__ == "__main__":
    unittest.main()