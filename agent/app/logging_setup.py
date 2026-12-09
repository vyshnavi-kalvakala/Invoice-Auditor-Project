"""Concise logging: one short line per event, with chatty libraries and probes silenced."""

import logging
import os

NOISY_LOGGERS = (
    "LiteLLM", "LiteLLM Router", "LiteLLM Proxy", "litellm", "httpx", "httpcore", "mcp",
    "botocore", "boto3", "urllib3", "qdrant_client", "ragas", "google_adk", "google_genai",
)
HIDDEN_ACCESS_PATHS = ("/health", "/mcp/")


class _HideProbeAccessLogs(logging.Filter):
    def filter(self, record):
        message = record.getMessage()
        return not any(path in message for path in HIDDEN_ACCESS_PATHS)



def configure_logging():
    # force replaces handlers that libraries (FastMCP, LiteLLM) install on import.
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)-5s %(message)s",
        datefmt="%H:%M:%S",
        force=True,
    )
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").addFilter(_HideProbeAccessLogs())
