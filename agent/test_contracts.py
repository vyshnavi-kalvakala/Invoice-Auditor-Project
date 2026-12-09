import unittest
from decimal import Decimal

from pydantic import ValidationError

from app.contracts.a2a import AgentRequest, AgentResponse
from app.contracts.audit import AuditRequest, AuditResult
from app.contracts.errors import AgentError
from app.contracts.extraction import ExtractionResult
from app.contracts.invoice import InvoiceLineItem, StructuredInvoice
from app.contracts.translation import TranslationResult


class ContractTests(unittest.TestCase):
    def test_structured_invoice_preserves_decimal_and_normalizes_currency(self):
        invoice = StructuredInvoice(
            invoice_number="INV-001",
            invoice_date="2026-11-17",
            currency="usd",
            total_amount="0.10",
            line_items=[
                InvoiceLineItem(
                    line_number=1,
                    item_code="SKU-1",
                    quantity="2.000",
                    unit_price="0.05",
                    line_total="0.10",
                )
            ],
        )

        self.assertEqual(invoice.currency, "USD")
        self.assertEqual(invoice.total_amount, Decimal("0.10"))
        self.assertEqual(invoice.line_items[0].quantity, Decimal("2.000"))

    def test_translation_confidence_is_bounded(self):
        with self.assertRaises(ValidationError):
            TranslationResult(
                source_language="de",
                translated_text="Invoice",
                translation_confidence=1.1,
                translation_was_performed=True,
            )

    def test_unknown_contract_fields_are_rejected(self):
        with self.assertRaises(ValidationError):
            ExtractionResult(
                raw_text="Invoice text",
                extraction_method="pdfplumber",
                file_path="invoice.pdf",
                unexpected="not allowed",
            )

    def test_audit_request_round_trip(self):
        request = AuditRequest(
            invoice_id=None,
            mode="initial",
            invoice=StructuredInvoice(
                invoice_number="INV-001",
                currency="EUR",
            ),
            source_language="de",
            translation_confidence=0.95,
        )

        restored = AuditRequest.model_validate_json(request.model_dump_json())
        self.assertEqual(restored, request)

    def test_completed_a2a_response_requires_result(self):
        request = AgentRequest[AuditRequest](
            thread_id="invoice-thread-1",
            requesting_agent="main-orchestrator",
            payload=AuditRequest(
                mode="initial",
                invoice=StructuredInvoice(),
                source_language="en",
                translation_confidence=1.0,
            ),
        )

        result = AuditResult(
            validation_status="passed",
            recommendation="approve",
        )
        response = AgentResponse[AuditResult](
            task_id=request.task_id,
            correlation_id=request.correlation_id,
            status="completed",
            result=result,
        )
        self.assertEqual(response.result.recommendation, "approve")

        with self.assertRaises(ValidationError):
            AgentResponse[AuditResult](
                task_id=request.task_id,
                correlation_id=request.correlation_id,
                status="completed",
            )

    def test_failed_a2a_response_requires_error(self):
        with self.assertRaises(ValidationError):
            AgentResponse[AuditResult](
                task_id="task-1",
                correlation_id="correlation-1",
                status="failed",
            )

        response = AgentResponse[AuditResult](
            task_id="task-1",
            correlation_id="correlation-1",
            status="failed",
            errors=[
                AgentError(
                    code="ERP_UNAVAILABLE",
                    message="Mock ERP is unavailable",
                    retryable=True,
                )
            ],
        )
        self.assertTrue(response.errors[0].retryable)


if __name__ == "__main__":
    unittest.main()
