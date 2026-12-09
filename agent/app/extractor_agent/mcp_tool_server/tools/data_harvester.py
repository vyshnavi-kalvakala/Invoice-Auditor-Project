"""Safe Extractor MCP adapter around the invoice extraction implementation."""

import os
from pathlib import Path
from typing import Any

from app.contracts.extraction import ExtractionRequest, ExtractionResult
from app.ingestion.files import SUPPORTED, sha256_file


def get_allowed_invoice_root() -> Path:
    configured_root = os.getenv("MCP_ALLOWED_INVOICE_DIR")
    if configured_root:
        return Path(configured_root).expanduser().resolve()

    data_root = os.getenv("INCOMING_DIR")
    if data_root:
        return (Path(data_root).expanduser() / "incoming").resolve()

    repository_root = Path(__file__).resolve().parents[4]
    return (repository_root / "data" / "incoming").resolve()


def validate_file_path(file_path: str, *, expected_suffixes: set[str]) -> Path:
    allowed_root = get_allowed_invoice_root()
    candidate = Path(file_path).expanduser().resolve()

    if not candidate.is_relative_to(allowed_root):
        raise ValueError("File must be inside the configured incoming directory.")
    if not candidate.is_file():
        raise ValueError("File does not exist or is not a regular file.")
    if candidate.suffix.lower() not in expected_suffixes:
        raise ValueError(f"Unsupported file extension: {candidate.suffix.lower()}")

    return candidate


def extract_file(file_path: str) -> dict[str, Any]:
    # Avoid loading OCR/document libraries merely to discover the MCP server.
    from app.extractor_agent.mcp_tool_server.tools.extract_invoice import extract_invoice

    return extract_invoice({"file_path": file_path})


def harvest_invoice(request: ExtractionRequest) -> ExtractionResult:
    """Extract invoice text after enforcing the MCP filesystem boundary."""
    invoice_path = validate_file_path(
        request.file_path,
        expected_suffixes=SUPPORTED,
    )

    if request.metadata_path:
        validate_file_path(request.metadata_path, expected_suffixes={".json"})

    actual_checksum = sha256_file(invoice_path)
    if (
        request.file_checksum is not None
        and request.file_checksum.lower() != actual_checksum
    ):
        raise ValueError("File checksum does not match the supplied checksum.")

    extracted = extract_file(str(invoice_path))
    return ExtractionResult(
        raw_text=extracted["raw_text"],
        extraction_method=extracted["extraction_method"],
        file_path=str(invoice_path),
        file_checksum=actual_checksum,
    )
