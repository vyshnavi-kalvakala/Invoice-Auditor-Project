"""Each A2A specialist runs as its own server on a dedicated port; the orchestrator keeps 8000."""

import os

DEFAULT_PORTS = {
    "extractor": 8001,
    "translator": 8002,
    "structurer": 8003,
    "validator": 8004,
    "reporter": 8005,
    "human-audit": 8006,
    "rag": 8007,
}

AGENT_PORTS = {
    name: int(os.getenv(f"A2A_{name.upper().replace('-', '_')}_PORT", port))
    for name, port in DEFAULT_PORTS.items()
}
