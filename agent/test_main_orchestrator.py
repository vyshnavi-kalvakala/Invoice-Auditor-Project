import unittest
from unittest.mock import Mock, patch

from app.contracts.a2a import AgentResponse
from app.contracts.errors import AgentError
from app.contracts.extraction import ExtractionResult
from app.contracts.business_validation import BusinessValidationResult
from app.contracts.invoice import StructuredInvoice
from app.contracts.reporting import ReportingResult
from app.contracts.structuring import StructuringResult
from app.contracts.translation import TranslationResult
from app.orchestrator_agent.a2a_client import (
    A2AClientError,
    ExtractorA2AClient,
    parse_extraction_response,
)
from app.orchestrator_agent.service import MainOrchestrator, OrchestrationError
from app.orchestrator_agent.agent_service import process_orchestration_message
from app.orchestrator_agent.translator_client import (
    TranslatorA2AClient,
    parse_translation_response,
)


class MainOrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.invoice = "/app/data/incoming/invoice.png"
        self.metadata = "/app/data/incoming/invoice.meta.json"
        self.monitor = patch(
            "app.orchestrator_agent.service.prepare_invoice",
            return_value={
                "file_path": self.invoice,
                "metadata_path": self.metadata,
                "metadata": {"invoice_id": "invoice-1001"},
                "metadata_found": True,
                "file_checksum": "a" * 64,
            },
        )
        self.monitor.start()
        self.addCleanup(self.monitor.stop)

    def test_orchestrator_delegates_extraction_then_runs_downstream_graph(self):
        extractor = Mock()
        translator = Mock()
        structurer = Mock()
        validator = Mock()
        reporter = Mock()
        downstream = Mock()
        downstream.invoke.return_value = {"validation_status": "passed"}

        def respond(request):
            self.assertEqual(request.requesting_agent, "main_orchestrator")
            self.assertEqual(request.invoice_id, "invoice-1001")
            return AgentResponse[ExtractionResult](
                task_id=request.task_id,
                correlation_id=request.correlation_id,
                status="completed",
                result=ExtractionResult(
                    raw_text="Invoice 1001",
                    extraction_method="tesseract",
                    file_path=request.payload.file_path,
                    file_checksum=request.payload.file_checksum,
                ),
            )

        extractor.extract.side_effect = respond

        def translate(request):
            self.assertEqual(request.payload.raw_text, "Invoice 1001")
            return AgentResponse[TranslationResult](
                task_id=request.task_id,
                correlation_id=request.correlation_id,
                status="completed",
                result=TranslationResult(
                    source_language="en",
                    translated_text="Invoice 1001",
                    translation_confidence=0.99,
                    translation_was_performed=False,
                ),
            )

        translator.translate.side_effect = translate

        def structure(request):
            self.assertEqual(request.payload.text, "Invoice 1001")
            return AgentResponse[StructuringResult](
                task_id=request.task_id,
                correlation_id=request.correlation_id,
                status="completed",
                result=StructuringResult(
                    invoice_data=StructuredInvoice(
                        invoice_number="1001",
                        vendor_name="Vendor A",
                        currency="USD",
                    ),
                ),
            )

        def validate(request):
            self.assertEqual(request.payload.invoice_data.invoice_number, "1001")
            return AgentResponse[BusinessValidationResult](
                task_id=request.task_id,
                correlation_id=request.correlation_id,
                status="completed",
                result=BusinessValidationResult(
                    validation_status="passed",
                    recommendation="approve",
                ),
            )

        def report(request):
            self.assertEqual(request.payload.validation.recommendation, "approve")
            return AgentResponse[ReportingResult](
                task_id=request.task_id,
                correlation_id=request.correlation_id,
                status="completed",
                result=ReportingResult(
                    report={"recommendation": "approve"},
                    report_json_path="/app/data/reports/invoice.report.json",
                    report_html_path="/app/data/reports/invoice.report.html",
                ),
            )

        structurer.structure.side_effect = structure
        validator.validate.side_effect = validate
        reporter.report.side_effect = report
        orchestrator = MainOrchestrator(
            extractor,
            downstream,
            translator,
            structurer,
            validator,
            reporter,
        )
        result = orchestrator.invoke({
            "file_path": self.invoice,
            "metadata_path": self.metadata,
        })

        self.assertEqual(result["validation_status"], "passed")
        downstream_state = downstream.invoke.call_args.args[0]
        self.assertEqual(downstream_state["raw_text"], "Invoice 1001")
        self.assertEqual(downstream_state["translated_text"], "Invoice 1001")
        self.assertFalse(downstream_state["translation_was_performed"])
        self.assertEqual(downstream_state["metadata"]["invoice_id"], "invoice-1001")
        self.assertEqual(downstream_state["invoice_data"]["invoice_number"], "1001")
        self.assertEqual(downstream_state["recommendation"], "approve")
        self.assertTrue(downstream_state["report_json_path"].endswith(".json"))
        self.assertTrue(downstream_state["report_html_path"].endswith(".html"))

    def test_orchestrator_stops_when_extractor_fails(self):
        extractor = Mock()
        translator = Mock()
        downstream = Mock()

        def respond(request):
            return AgentResponse[ExtractionResult](
                task_id=request.task_id,
                correlation_id=request.correlation_id,
                status="failed",
                errors=[AgentError(code="MCP_TIMEOUT", message="Timed out")],
            )

        extractor.extract.side_effect = respond
        with self.assertRaisesRegex(OrchestrationError, "MCP_TIMEOUT"):
            MainOrchestrator(extractor, downstream, translator).invoke({
                "file_path": self.invoice,
                "metadata_path": self.metadata,
            })
        downstream.invoke.assert_not_called()
        translator.translate.assert_not_called()

    def test_orchestrator_stops_when_translator_fails(self):
        extractor = Mock()
        translator = Mock()
        downstream = Mock()

        def extract(request):
            return AgentResponse[ExtractionResult](
                task_id=request.task_id,
                correlation_id=request.correlation_id,
                status="completed",
                result=ExtractionResult(
                    raw_text="Rechnung 1001",
                    extraction_method="tesseract",
                    file_path=request.payload.file_path,
                    file_checksum=request.payload.file_checksum,
                ),
            )

        def translate(request):
            return AgentResponse[TranslationResult](
                task_id=request.task_id,
                correlation_id=request.correlation_id,
                status="failed",
                errors=[AgentError(
                    code="TRANSLATION_TIMEOUT",
                    message="Timed out",
                    retryable=True,
                )],
            )

        extractor.extract.side_effect = extract
        translator.translate.side_effect = translate
        with self.assertRaisesRegex(OrchestrationError, "TRANSLATION_TIMEOUT"):
            MainOrchestrator(extractor, downstream, translator).invoke({
                "file_path": self.invoice,
                "metadata_path": self.metadata,
            })
        downstream.invoke.assert_not_called()


class A2AExtractorClientTests(unittest.TestCase):
    def make_request(self):
        from app.contracts.a2a import AgentRequest
        from app.contracts.extraction import ExtractionRequest
        return AgentRequest[ExtractionRequest](
            task_id="task-1",
            correlation_id="correlation-1",
            thread_id="thread-1",
            requesting_agent="main_orchestrator",
            payload=ExtractionRequest(file_path="/app/data/invoice.pdf"),
        )

    def test_parses_contract_from_a2a_artifact(self):
        request = self.make_request()
        contract = AgentResponse[ExtractionResult](
            task_id=request.task_id,
            correlation_id=request.correlation_id,
            status="completed",
            result=ExtractionResult(
                raw_text="Invoice",
                extraction_method="pdfplumber",
                file_path=request.payload.file_path,
            ),
        )
        parsed = parse_extraction_response(
            {"jsonrpc": "2.0", "result": {"artifacts": [{"parts": [
                {"kind": "text", "text": contract.model_dump_json()}
            ]}]}},
            expected=request,
        )
        self.assertEqual(parsed, contract)

    def test_rejects_response_identity_mismatch(self):
        request = self.make_request()
        wrong = AgentResponse[ExtractionResult](
            task_id="other-task",
            correlation_id=request.correlation_id,
            status="completed",
            result=ExtractionResult(
                raw_text="Invoice",
                extraction_method="pdfplumber",
                file_path=request.payload.file_path,
            ),
        )
        with self.assertRaisesRegex(A2AClientError, "identity mismatch"):
            parse_extraction_response(
                {"result": {"parts": [{"text": wrong.model_dump_json()}]}},
                expected=request,
            )

    @patch("app.orchestrator_agent.a2a_client.httpx.Client")
    def test_client_uses_a2a_message_send(self, client_type):
        request = self.make_request()
        contract = AgentResponse[ExtractionResult](
            task_id=request.task_id,
            correlation_id=request.correlation_id,
            status="completed",
            result=ExtractionResult(
                raw_text="Invoice",
                extraction_method="pdfplumber",
                file_path=request.payload.file_path,
            ),
        )
        http_response = Mock()
        http_response.json.return_value = {
            "result": {"parts": [{"text": contract.model_dump_json()}]}
        }
        client_type.return_value.__enter__.return_value.post.return_value = http_response

        result = ExtractorA2AClient(
            endpoint="http://extractor/a2a/extractor",
            attempts=1,
        ).extract(request)

        self.assertEqual(result, contract)
        payload = client_type.return_value.__enter__.return_value.post.call_args.kwargs["json"]
        self.assertEqual(payload["method"], "message/send")
        self.assertEqual(payload["params"]["message"]["contextId"], "thread-1")


class A2ATranslatorClientTests(unittest.TestCase):
    def make_request(self):
        from app.contracts.a2a import AgentRequest
        from app.contracts.translation import TranslationRequest
        return AgentRequest[TranslationRequest](
            task_id="translation-task-1",
            correlation_id="translation-correlation-1",
            thread_id="thread-1",
            requesting_agent="main_orchestrator",
            payload=TranslationRequest(raw_text="Rechnung 1001"),
        )

    def make_response(self, request):
        return AgentResponse[TranslationResult](
            task_id=request.task_id,
            correlation_id=request.correlation_id,
            status="completed",
            result=TranslationResult(
                source_language="de",
                translated_text="Invoice 1001",
                translation_confidence=0.98,
                translation_was_performed=True,
            ),
        )

    def test_parses_translation_contract_from_a2a_artifact(self):
        request = self.make_request()
        contract = self.make_response(request)
        parsed = parse_translation_response(
            {"result": {"artifacts": [{"parts": [
                {"kind": "text", "text": contract.model_dump_json()}
            ]}]}},
            expected=request,
        )
        self.assertEqual(parsed, contract)

    @patch("app.orchestrator_agent.translator_client.httpx.Client")
    def test_client_uses_a2a_message_send(self, client_type):
        request = self.make_request()
        contract = self.make_response(request)
        http_response = Mock()
        http_response.json.return_value = {
            "result": {"parts": [{"text": contract.model_dump_json()}]}
        }
        client_type.return_value.__enter__.return_value.post.return_value = (
            http_response
        )

        result = TranslatorA2AClient(
            endpoint="http://translator/a2a/translator",
            attempts=1,
        ).translate(request)

        self.assertEqual(result, contract)
        payload = client_type.return_value.__enter__.return_value.post.call_args.kwargs["json"]
        self.assertEqual(payload["method"], "message/send")
        self.assertEqual(
            payload["params"]["message"]["contextId"],
            "thread-1",
        )


class OrchestratorAgentServiceTests(unittest.IsolatedAsyncioTestCase):
    @patch("app.orchestrator_agent.agent_service.build_main_orchestrator")
    async def test_agent_tool_runs_the_specialist_pipeline(self, build):
        pipeline = Mock()
        pipeline.invoke.return_value = {
            "validation_status": "passed",
            "recommendation": "approve",
        }
        build.return_value = pipeline

        from app.contracts.a2a import AgentRequest
        from app.contracts.orchestration import OrchestrationRequest

        request = AgentRequest[OrchestrationRequest](
            task_id="orchestrator-task-1",
            correlation_id="orchestrator-correlation-1",
            thread_id="invoice-thread-1",
            requesting_agent="invoice_monitor",
            payload=OrchestrationRequest(
                file_path="/app/data/incoming/invoice.pdf",
                file_checksum="a" * 64,
                metadata_path="/app/data/incoming/invoice.meta.json",
            ),
        )
        response = await process_orchestration_message(
            request.model_dump_json()
        )
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.result.state["recommendation"], "approve")
        pipeline.invoke.assert_called_once()


if __name__ == "__main__":
    unittest.main()
