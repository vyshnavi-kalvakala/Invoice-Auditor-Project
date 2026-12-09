import logging
import os
import time

import requests
from sqlalchemy import text

from app.connections.postgres_config import engine
from app.connections.qdrant_config import get_qdrant_client
from app.connections.redis_config import get_redis_client


logger = logging.getLogger(__name__)
MOCK_ERP_URL = os.getenv("MOCK_ERP_URL", "http://mock-erp:8000").rstrip("/")


def check_dependencies() -> dict[str, dict[str, str]]:
    """Check every mandatory runtime dependency once."""
    checks: dict[str, dict[str, str]] = {}

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        checks["postgres"] = {"status": "ok"}
    except Exception as exc:
        checks["postgres"] = {
            "status": "error",
            "error": type(exc).__name__,
        }

    try:
        get_qdrant_client().get_collections()
        checks["qdrant"] = {"status": "ok"}
    except Exception as exc:
        checks["qdrant"] = {
            "status": "error",
            "error": type(exc).__name__,
        }

    try:
        if get_redis_client().ping() is not True:
            raise RuntimeError("Redis PING did not return true")
        checks["redis"] = {"status": "ok"}
    except Exception as exc:
        checks["redis"] = {
            "status": "error",
            "error": type(exc).__name__,
        }

    try:
        response = requests.get(f"{MOCK_ERP_URL}/health", timeout=2)
        response.raise_for_status()
        checks["mock-erp"] = {"status": "ok"}
    except Exception as exc:
        checks["mock-erp"] = {
            "status": "error",
            "error": type(exc).__name__,
        }

    return checks


def dependencies_ready(checks: dict[str, dict[str, str]]) -> bool:
    return bool(checks) and all(
        check.get("status") == "ok"
        for check in checks.values()
    )


def wait_for_dependencies() -> None:
    """Wait a bounded period, then fail startup with a clear error."""
    max_attempts = int(os.getenv("STARTUP_MAX_ATTEMPTS", "10"))
    retry_seconds = float(os.getenv("STARTUP_RETRY_SECONDS", "2"))

    if max_attempts < 1:
        raise ValueError("STARTUP_MAX_ATTEMPTS must be at least 1")
    if retry_seconds < 0:
        raise ValueError("STARTUP_RETRY_SECONDS cannot be negative")

    last_checks: dict[str, dict[str, str]] = {}

    for attempt in range(1, max_attempts + 1):
        last_checks = check_dependencies()
        if dependencies_ready(last_checks):
            logger.info(
                "All mandatory dependencies are ready on attempt %d/%d",
                attempt,
                max_attempts,
            )
            return

        logger.warning(
            "Dependencies not ready on attempt %d/%d: %s",
            attempt,
            max_attempts,
            last_checks,
        )
        if attempt < max_attempts:
            time.sleep(retry_seconds)

    raise RuntimeError(
        "Mandatory dependencies did not become ready after "
        f"{max_attempts} attempts: {last_checks}"
    )
