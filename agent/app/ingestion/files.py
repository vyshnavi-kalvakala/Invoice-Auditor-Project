"""Invoice file helpers shared by the monitor, orchestrator and extractor tools."""

import hashlib
import json
from pathlib import Path
from typing import Any

SUPPORTED = {'.pdf', '.docx', '.png', '.jpg', '.jpeg'}


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def prepare_invoice(state: dict[str, Any]) -> dict[str, Any]:
    """Validate the invoice/sidecar pair and load the JSON sidecar."""
    path = Path(state['file_path']).resolve()
    if not path.is_file() or path.suffix.lower() not in SUPPORTED:
        raise ValueError(f'Unsupported or missing invoice file: {path}')
    meta_path = Path(state.get('metadata_path') or path.with_name(f'{path.stem}.meta.json'))
    if not meta_path.is_file():
        raise FileNotFoundError(f'Metadata sidecar not ready: {meta_path}')
    with meta_path.open('r', encoding='utf-8-sig') as f:
        metadata = json.load(f)
    if not isinstance(metadata, dict):
        raise ValueError(f'Metadata must be a JSON object: {meta_path}')
    return {
        'file_path': str(path),
        'metadata_path': str(meta_path.resolve()),
        'metadata': metadata,
        'metadata_found': True,
        'file_checksum': state.get('file_checksum') or sha256_file(path),
    }
