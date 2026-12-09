import unittest
from pathlib import Path
from unittest.mock import patch

from mcp import Client

from app.contracts.extraction import ExtractionRequest, ExtractionResult
from app.extractor_agent.mcp_tool_server.server import extractor_mcp_server as invoice_mcp_server
from app.extractor_agent.mcp_tool_server.tools.data_harvester import harvest_invoice

TOOLS = "app.extractor_agent.mcp_tool_server.tools.data_harvester"


class DataHarvesterTests(unittest.TestCase):
    def setUp(self):
        self.incoming = (Path(__file__).resolve().parent / "test-incoming").resolve()
        self.invoice = self.incoming / "invoice.pdf"
        self.checksum = "a" * 64
        self.allowed_root = patch(
            f"{TOOLS}.get_allowed_invoice_root",
            return_value=self.incoming,
        )
        self.allowed_root.start()

    def tearDown(self):
        self.allowed_root.stop()

    @patch(
        f"{TOOLS}.extract_file",
        return_value={
            "raw_text": "Invoice 1001",
            "extraction_method": "pdfplumber",
        },
    )
    @patch(
        f"{TOOLS}.sha256_file",
        return_value="a" * 64,
    )
    @patch.object(Path, "is_file", return_value=True)
    def test_extracts_file_and_returns_contract(
        self,
        is_file,
        sha256_file,
        extract_file,
    ):
        result = harvest_invoice(
            ExtractionRequest(
                file_path=str(self.invoice),
                file_checksum=self.checksum,
            )
        )

        self.assertIsInstance(result, ExtractionResult)
        self.assertEqual(result.raw_text, "Invoice 1001")
        self.assertEqual(result.file_checksum, self.checksum)
        extract_file.assert_called_once_with(str(self.invoice))

    def test_rejects_path_outside_allowed_directory(self):
        outside_file = self.incoming.parent / "outside.pdf"
        with self.assertRaisesRegex(ValueError, "configured incoming directory"):
            harvest_invoice(ExtractionRequest(file_path=str(outside_file)))

    @patch.object(Path, "is_file", return_value=True)
    def test_rejects_unsupported_extension(self, is_file):
        unsupported = self.incoming / "invoice.txt"

        with self.assertRaisesRegex(ValueError, "Unsupported file extension"):
            harvest_invoice(ExtractionRequest(file_path=str(unsupported)))

    @patch(
        f"{TOOLS}.sha256_file",
        return_value="a" * 64,
    )
    @patch.object(Path, "is_file", return_value=True)
    def test_rejects_checksum_mismatch(self, is_file, sha256_file):
        with patch(
            f"{TOOLS}.extract_file"
        ) as extract_file:
            with self.assertRaisesRegex(ValueError, "checksum does not match"):
                harvest_invoice(
                    ExtractionRequest(
                        file_path=str(self.invoice),
                        file_checksum="0" * 64,
                    )
                )
            extract_file.assert_not_called()


class DataHarvesterMcpTests(unittest.IsolatedAsyncioTestCase):
    async def test_tool_returns_structured_extraction_result(self):
        expected = ExtractionResult(
            raw_text="Invoice 1001",
            extraction_method="pdfplumber",
            file_path="/app/data/incoming/invoice.pdf",
            file_checksum="a" * 64,
        )

        with patch(
            "app.extractor_agent.mcp_tool_server.server.harvest_invoice",
            return_value=expected,
        ):
            async with Client(invoice_mcp_server, raise_exceptions=True) as client:
                result = await client.call_tool(
                    "data_harvester",
                    {"file_path": expected.file_path},
                )

        parsed = ExtractionResult.model_validate(result.structured_content)
        self.assertEqual(parsed, expected)


if __name__ == "__main__":
    unittest.main()
