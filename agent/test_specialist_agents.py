import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app.business_validation_agent.service import (
    process_business_validation_request,
)
from app.contracts.a2a import AgentRequest, AgentResponse
from app.contracts.business_validation import (
    BusinessValidationRequest,
    BusinessValidationResult,
)
from app.contracts.invoice import StructuredInvoice
from app.contracts.reporting import ReportingRequest, ReportingResult
from app.contracts.structuring import StructuringRequest, StructuringResult
from app.reporting_agent.service import process_reporting_request
from app.orchestrator_agent.a2a_client import A2AClientError
from app.orchestrator_agent.specialist_client import parse_specialist_response
from app.orchestrator_agent.structuring_client import StructuringA2AClient
from app.reporting_agent.service import report_with_existing_pipeline
from app.structuring_agent.service import (
    process_structuring_request,
    structure_with_existing_pipeline,
)
from app.business_validation_agent.service import validate_with_existing_pipeline


class SpecialistAgentServiceTests(unittest.IsolatedAsyncioTestCase):
    def make_request(self, payload):
        return AgentRequest[type(payload)](
            task_id="task-1",
            correlation_id="correlation-1",
            thread_id="invoice-1",
            invoice_id="invoice-1",
            requesting_agent="main_orchestrator",
            payload=payload,
        )

    async def test_structuring_success_preserves_identity(self):
        request = self.make_request(StructuringRequest(text="Invoice 1"))
        expected = StructuringResult(
            invoice_data=StructuredInvoice(
                invoice_number="1",
                currency="usd",
            )
        )
        response = await process_structuring_request(
            request,
            structurer=AsyncMock(return_value=expected),
        )
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.task_id, request.task_id)
        self.assertEqual(response.result.invoice_data.currency, "USD")

    async def test_structuring_timeout_is_retryable(self):
        request = self.make_request(StructuringRequest(text="Invoice 1"))
        response = await process_structuring_request(
            request,
            structurer=AsyncMock(side_effect=asyncio.TimeoutError()),
        )
        self.assertEqual(response.errors[0].code, "STRUCTURING_TIMEOUT")
        self.assertTrue(response.errors[0].retryable)

    async def test_business_validation_success(self):
        request = self.make_request(BusinessValidationRequest(
            invoice_data=StructuredInvoice(invoice_number="1")
        ))
        expected = BusinessValidationResult(
            validation_status="passed",
            recommendation="approve",
        )
        response = await process_business_validation_request(
            request,
            validator=AsyncMock(return_value=expected),
        )
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.result.recommendation, "approve")

    async def test_business_validation_failure_is_typed(self):
        request = self.make_request(BusinessValidationRequest(
            invoice_data=StructuredInvoice(invoice_number="1")
        ))
        response = await process_business_validation_request(
            request,
            validator=AsyncMock(side_effect=RuntimeError("ERP detail")),
        )
        self.assertEqual(
            response.errors[0].code,
            "BUSINESS_VALIDATION_FAILED",
        )
        self.assertNotIn("ERP detail", response.errors[0].message)

    async def test_reporting_success_returns_only_json_and_html_paths(self):
        validation = BusinessValidationResult(
            validation_status="passed",
            recommendation="approve",
        )
        request = self.make_request(ReportingRequest(
            file_path="/app/data/incoming/invoice.pdf",
            file_checksum="a" * 64,
            invoice_data=StructuredInvoice(invoice_number="1"),
            source_language="en",
            translation_confidence=0.99,
            translation_was_performed=False,
            extraction_method="pdfplumber",
            validation=validation,
        ))
        expected = ReportingResult(
            report={"recommendation": "approve"},
            report_json_path="/app/data/reports/invoice.report.json",
            report_html_path="/app/data/reports/invoice.report.html",
        )
        response = await process_reporting_request(
            request,
            reporter=AsyncMock(return_value=expected),
        )
        self.assertEqual(response.status, "completed")
        self.assertTrue(response.result.report_json_path.endswith(".json"))
        self.assertTrue(response.result.report_html_path.endswith(".html"))
        self.assertFalse(hasattr(response.result, "report_csv_path"))
        self.assertFalse(hasattr(response.result, "report_pdf_path"))

    async def test_reporting_storage_failure_is_retryable(self):
        validation = BusinessValidationResult(
            validation_status="passed",
            recommendation="approve",
        )
        request = self.make_request(ReportingRequest(
            file_path="/app/data/incoming/invoice.pdf",
            file_checksum="a" * 64,
            invoice_data=StructuredInvoice(invoice_number="1"),
            source_language="en",
            translation_confidence=0.99,
            translation_was_performed=False,
            extraction_method="pdfplumber",
            validation=validation,
        ))
        response = await process_reporting_request(
            request,
            reporter=AsyncMock(side_effect=OSError("disk error")),
        )
        self.assertEqual(response.errors[0].code, "REPORT_STORAGE_UNAVAILABLE")
        self.assertTrue(response.errors[0].retryable)

    @patch("app.structuring_agent.mcp_client.structure_invoice_via_mcp", new_callable=AsyncMock)
    async def test_structuring_adapter_delegates_to_mcp(self, client):
        client.return_value = StructuringResult(
            invoice_data=StructuredInvoice(invoice_number="INV-1", currency="usd"),
        )
        result = await structure_with_existing_pipeline(
            StructuringRequest(text="Invoice INV-1"),
        )
        client.assert_awaited_once()
        self.assertEqual(result.invoice_data.currency, "USD")

    @patch("app.business_validation_agent.mcp_client.validate_invoice_via_mcp", new_callable=AsyncMock)
    async def test_validation_adapter_delegates_to_mcp(self, client):
        client.return_value = BusinessValidationResult(
            validation_status="passed",
            recommendation="approve",
        )
        result = await validate_with_existing_pipeline(
            BusinessValidationRequest(
                invoice_data=StructuredInvoice(invoice_number="INV-1")
            )
        )
        client.assert_awaited_once()
        self.assertEqual(result.validation_status, "passed")

    @patch("app.reporting_agent.mcp_client.generate_report_via_mcp", new_callable=AsyncMock)
    async def test_reporting_adapter_delegates_to_mcp(self, client):
        client.return_value = ReportingResult(
            report={"recommendation": "approve"},
            report_json_path="/reports/invoice.json",
            report_html_path="/reports/invoice.html",
        )
        request = ReportingRequest(
            file_path="/app/data/incoming/invoice.pdf",
            file_checksum="a" * 64,
            invoice_data=StructuredInvoice(invoice_number="INV-1"),
            source_language="de",
            translation_confidence=0.98,
            translation_was_performed=True,
            extraction_method="pdfplumber",
            validation=BusinessValidationResult(
                validation_status="passed",
                recommendation="approve",
            ),
        )
        result = await report_with_existing_pipeline(request)
        client.assert_awaited_once_with(request)
        self.assertEqual(result.report_html_path, "/reports/invoice.html")


class SpecialistA2AClientTests(unittest.TestCase):
    def setUp(self):
        self.request = AgentRequest[StructuringRequest](
            task_id="task-1",
            correlation_id="correlation-1",
            thread_id="invoice-1",
            requesting_agent="main_orchestrator",
            payload=StructuringRequest(text="Invoice 1"),
        )
        self.response = AgentResponse[StructuringResult](
            task_id="task-1",
            correlation_id="correlation-1",
            status="completed",
            result=StructuringResult(
                invoice_data=StructuredInvoice(invoice_number="1")
            ),
        )

    @patch("app.orchestrator_agent.specialist_client.httpx.Client")
    def test_structuring_client_uses_standard_a2a_message_send(self, client_type):
        http_response = Mock()
        http_response.json.return_value = {
            "result": {
                "artifacts": [{
                    "parts": [{
                        "kind": "text",
                        "text": self.response.model_dump_json(),
                    }]
                }]
            }
        }
        client_type.return_value.__enter__.return_value.post.return_value = (
            http_response
        )
        result = StructuringA2AClient(
            endpoint="http://agent/a2a/structurer",
            attempts=1,
        ).structure(self.request)
        self.assertEqual(result, self.response)
        sent = client_type.return_value.__enter__.return_value.post.call_args.kwargs[
            "json"
        ]
        self.assertEqual(sent["method"], "message/send")
        self.assertEqual(sent["params"]["message"]["contextId"], "invoice-1")

    def test_specialist_parser_rejects_identity_mismatch(self):
        wrong = self.response.model_copy(update={"task_id": "other"})
        with self.assertRaisesRegex(A2AClientError, "identity mismatch"):
            parse_specialist_response(
                {"result": {"parts": [{"text": wrong.model_dump_json()}]}},
                request=self.request,
                response_type=AgentResponse[StructuringResult],
                agent_name="Structuring Agent",
            )


if __name__ == "__main__":
    unittest.main()
