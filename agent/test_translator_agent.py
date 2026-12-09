import asyncio
import unittest
from unittest.mock import AsyncMock

from app.contracts.a2a import AgentRequest
from app.contracts.translation import TranslationRequest, TranslationResult
from app.translator_agent.service import (
    process_a2a_message,
    process_translation_request,
)


class TranslatorAgentServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.request = AgentRequest[TranslationRequest](
            task_id="translation-task-1",
            correlation_id="translation-correlation-1",
            thread_id="invoice-1001",
            invoice_id="1001",
            requesting_agent="main_orchestrator",
            payload=TranslationRequest(raw_text="Rechnung 1001"),
        )

    async def test_success_preserves_identity_and_translation_result(self):
        expected = TranslationResult(
            source_language="de",
            translated_text="Invoice 1001",
            translation_confidence=0.98,
            translation_was_performed=True,
        )
        translator = AsyncMock(return_value=expected)
        response = await process_translation_request(
            self.request,
            translator=translator,
        )
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.task_id, self.request.task_id)
        self.assertEqual(response.correlation_id, self.request.correlation_id)
        self.assertEqual(response.result, expected)
        translator.assert_awaited_once_with(self.request.payload)

    async def test_english_text_is_valid_without_translation(self):
        expected = TranslationResult(
            source_language="en",
            translated_text="Invoice 1001",
            translation_confidence=0.99,
            translation_was_performed=False,
        )
        response = await process_translation_request(
            self.request,
            translator=AsyncMock(return_value=expected),
        )
        self.assertFalse(response.result.translation_was_performed)
        self.assertEqual(response.result.translated_text, "Invoice 1001")

    async def test_timeout_returns_retryable_failure(self):
        response = await process_translation_request(
            self.request,
            translator=AsyncMock(side_effect=asyncio.TimeoutError()),
        )
        self.assertEqual(response.status, "failed")
        self.assertEqual(response.errors[0].code, "TRANSLATION_TIMEOUT")
        self.assertTrue(response.errors[0].retryable)

    async def test_invalid_model_content_returns_retryable_failure(self):
        response = await process_translation_request(
            self.request,
            translator=AsyncMock(side_effect=ValueError("Invalid text")),
        )
        self.assertEqual(response.errors[0].code, "TRANSLATION_FAILED")
        self.assertTrue(response.errors[0].retryable)

    async def test_connection_failure_returns_retryable_failure(self):
        response = await process_translation_request(
            self.request,
            translator=AsyncMock(side_effect=ConnectionError("unavailable")),
        )
        self.assertEqual(response.errors[0].code, "TRANSLATION_UNAVAILABLE")
        self.assertTrue(response.errors[0].retryable)
        self.assertNotIn("connection", response.errors[0].message.lower())

    async def test_a2a_json_round_trip(self):
        expected = TranslationResult(
            source_language="de",
            translated_text="Invoice 1001",
            translation_confidence=0.98,
            translation_was_performed=True,
        )
        response = await process_a2a_message(
            self.request.model_dump_json(),
            translator=AsyncMock(return_value=expected),
        )
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.result, expected)

    async def test_invalid_a2a_message_returns_contract_failure(self):
        response = await process_a2a_message('{"task_id":"bad-task"}')
        self.assertEqual(response.status, "failed")
        self.assertEqual(response.task_id, "bad-task")
        self.assertEqual(response.errors[0].code, "INVALID_AGENT_REQUEST")


if __name__ == "__main__":
    unittest.main()
