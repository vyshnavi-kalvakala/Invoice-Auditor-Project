import asyncio
import unittest
from unittest.mock import AsyncMock

from app.contracts.a2a import AgentRequest
from app.contracts.extraction import ExtractionRequest, ExtractionResult
from app.extractor_agent.service import (
    process_a2a_message,
    process_extraction_request,
)


class ExtractorAgentServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.request = AgentRequest[ExtractionRequest](
            task_id="task-1001",
            correlation_id="correlation-1001",
            thread_id="invoice-1001",
            invoice_id="1001",
            requesting_agent="main_orchestrator",
            payload=ExtractionRequest(
                file_path="/app/data/incoming/invoice.pdf",
                file_checksum="a" * 64,
            ),
        )

    async def test_success_returns_extraction_and_preserves_task_identity(self):
        expected = ExtractionResult(
            raw_text="Invoice 1001",
            extraction_method="pdfplumber",
            file_path=self.request.payload.file_path,
            file_checksum="a" * 64,
        )
        harvester = AsyncMock(return_value=expected)

        response = await process_extraction_request(
            self.request,
            harvester=harvester,
        )

        self.assertEqual(response.status, "completed")
        self.assertEqual(response.task_id, self.request.task_id)
        self.assertEqual(response.correlation_id, self.request.correlation_id)
        self.assertEqual(response.result, expected)
        self.assertEqual(response.errors, [])
        harvester.assert_awaited_once_with(self.request.payload)

    async def test_invalid_file_returns_non_retryable_failure(self):
        harvester = AsyncMock(side_effect=ValueError("Unsupported file extension: .txt"))

        response = await process_extraction_request(
            self.request,
            harvester=harvester,
        )

        self.assertEqual(response.status, "failed")
        self.assertEqual(response.errors[0].code, "INVALID_INVOICE_FILE")
        self.assertFalse(response.errors[0].retryable)

    async def test_mcp_connection_failure_is_retryable(self):
        harvester = AsyncMock(side_effect=ConnectionError("connection refused"))

        response = await process_extraction_request(
            self.request,
            harvester=harvester,
        )

        self.assertEqual(response.status, "failed")
        self.assertEqual(response.errors[0].code, "MCP_UNAVAILABLE")
        self.assertTrue(response.errors[0].retryable)
        self.assertNotIn("connection refused", response.errors[0].message)

    async def test_mcp_timeout_is_retryable(self):
        harvester = AsyncMock(side_effect=asyncio.TimeoutError())

        response = await process_extraction_request(
            self.request,
            harvester=harvester,
        )

        self.assertEqual(response.errors[0].code, "MCP_TIMEOUT")
        self.assertTrue(response.errors[0].retryable)

    async def test_a2a_json_round_trip(self):
        expected = ExtractionResult(
            raw_text="Invoice 1001",
            extraction_method="pdfplumber",
            file_path=self.request.payload.file_path,
            file_checksum="a" * 64,
        )

        response = await process_a2a_message(
            self.request.model_dump_json(),
            harvester=AsyncMock(return_value=expected),
        )

        self.assertEqual(response.status, "completed")
        self.assertEqual(response.result, expected)

    async def test_invalid_a2a_json_returns_contract_failure(self):
        response = await process_a2a_message(
            '{"task_id":"task-bad"}',
            harvester=AsyncMock(),
        )

        self.assertEqual(response.status, "failed")
        self.assertEqual(response.task_id, "task-bad")
        self.assertTrue(response.correlation_id)
        self.assertEqual(response.errors[0].code, "INVALID_AGENT_REQUEST")


if __name__ == "__main__":
    unittest.main()
