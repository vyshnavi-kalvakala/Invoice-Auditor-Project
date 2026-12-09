"""Extractor MCP tool implementation."""

import os
from pathlib import Path
from typing import Any
import pdfplumber
from docx import Document
from PIL import Image, ImageOps, ImageEnhance
import pytesseract


OCR_LANGUAGES = os.getenv(
    "TESSERACT_LANGUAGES",
    "eng+deu+spa",
).strip() or "eng+deu+spa"


def _ocr_image(image: Image.Image) -> str:
    image = ImageOps.grayscale(image)
    image = ImageEnhance.Contrast(image).enhance(1.8)
    return pytesseract.image_to_string(
        image,
        lang=OCR_LANGUAGES,
        config="--psm 6",
    )

def extract_invoice(state: dict[str, Any]) -> dict[str, Any]:
    path = Path(state['file_path'])
    suffix = path.suffix.lower()
    method = suffix.lstrip('.')
    text = ''
    if suffix == '.pdf':
        pages = []
        with pdfplumber.open(path) as pdf:
            pages = [(p.extract_text() or '').strip() for p in pdf.pages]
        text = '\n\n'.join(p for p in pages if p)
        if len(text.strip()) < 20:
            # Scanned PDF fallback: pdf2image requires Poppler installed in the container.
            from pdf2image import convert_from_path
            images = convert_from_path(str(path), dpi=250)
            text = '\n\n'.join(_ocr_image(img) for img in images)
            method = 'tesseract_pdf_fallback'
        else:
            method = 'pdfplumber'
    elif suffix == '.docx':
        doc = Document(str(path))
        chunks = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                chunks.append(' | '.join(cell.text.strip() for cell in row.cells))
        text, method = '\n'.join(chunks), 'python-docx'
    elif suffix in {'.png', '.jpg', '.jpeg'}:
        with Image.open(path) as image:
            text = _ocr_image(image)
        method = 'tesseract'
    else:
        raise ValueError(f'Unsupported extension: {suffix}')
    if not text.strip():
        raise ValueError(f'No text could be extracted from {path.name}')
    return {'raw_text': text.strip(), 'extraction_method': method}
