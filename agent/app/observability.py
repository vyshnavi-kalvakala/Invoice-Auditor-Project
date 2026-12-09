"""Langfuse observability: LiteLLM generation tracing and LangGraph callbacks.

Disabled (no-op) unless LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set.
"""

import logging
import os
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

logger = logging.getLogger(__name__)

_initialized = False
_llm_context: ContextVar[dict[str, Any] | None] = ContextVar("llm_context", default=None)


def llm_metadata(
    agent: str, operation: str, *, session_id: str | None = None, tags: list[str] | None = None,
) -> dict[str, Any]:
    """LiteLLM `metadata=` that names the generation and trace in Langfuse."""
    name = f"{agent} / {operation}"
    metadata: dict[str, Any] = {"generation_name": name, "trace_name": name, "tags": [agent, *(tags or [])]}
    session_id = session_id or (_llm_context.get() or {}).get("session_id")
    if session_id:
        metadata["session_id"] = session_id
    return metadata


def _register_litellm_context_hook(litellm) -> None:
    from litellm.integrations.custom_logger import CustomLogger

    class ContextMetadata(CustomLogger):
        """Names LLM calls made inside an observed span that carry no explicit metadata."""

        def log_pre_api_call(self, model, messages, kwargs):
            context = _llm_context.get()
            params = kwargs.get("litellm_params") if isinstance(kwargs, dict) else None
            if not context or not isinstance(params, dict):
                return
            metadata = params.get("metadata")
            if not isinstance(metadata, dict):
                metadata = params["metadata"] = {}
            for key, value in context.items():
                metadata.setdefault(key, value)

    if not any(type(cb).__name__ == "ContextMetadata" for cb in litellm.input_callback):
        litellm.input_callback.append(ContextMetadata())


def is_enabled() -> bool:
    return bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))


def init_observability() -> bool:
    """Register the LiteLLM Langfuse (OTEL) callback; idempotent and never raises."""
    global _initialized
    if _initialized:
        return True
    if not is_enabled():
        logger.info("Langfuse disabled: LANGFUSE_PUBLIC_KEY/LANGFUSE_SECRET_KEY not set")
        return False
    try:
        import litellm
        from litellm.integrations.langfuse.langfuse_otel import LangfuseOtelLogger

        class LangfuseGenerationLogger(LangfuseOtelLogger):
            def _create_open_telemetry_config_from_langfuse_env(self):
                config = super()._create_open_telemetry_config_from_langfuse_env()
                config.skip_set_global = True
                return config

            def _maybe_log_raw_request(self, kwargs, response_obj, start_time, end_time, parent_span):
                return None

        # LiteLLM's langfuse_otel integration reads LANGFUSE_OTEL_HOST.
        os.environ.setdefault("LANGFUSE_OTEL_HOST", os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com"))
        os.environ["USE_OTEL_LITELLM_REQUEST_SPAN"] = "true"
        generation_logger = LangfuseGenerationLogger()
        for hook in ("success_callback", "failure_callback"):
            callbacks = getattr(litellm, hook)
            callbacks[:] = [callback for callback in callbacks if callback != "langfuse_otel"]
            callbacks.append(generation_logger)
        _register_litellm_context_hook(litellm)
        _initialized = True
        logger.info("Langfuse tracing enabled")
    except Exception:
        logger.exception("Langfuse initialisation failed; continuing without tracing")
    return _initialized


def langgraph_config(
    config: dict[str, Any] | None = None,
    *,
    session_id: str | None = None,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Return a LangGraph run config with the Langfuse callback attached."""
    merged = dict(config or {})
    if not init_observability():
        return merged
    try:
        from langfuse.langchain import CallbackHandler

        merged["callbacks"] = [*merged.get("callbacks", []), CallbackHandler()]
        metadata = dict(merged.get("metadata", {}))
        if session_id:
            metadata["langfuse_session_id"] = session_id
        if tags:
            metadata["langfuse_tags"] = tags
        merged["metadata"] = metadata
    except Exception:
        logger.exception("Langfuse callback unavailable; continuing without tracing")
    return merged


def llm_callbacks() -> list[Any]:
    """Langfuse callbacks for LangChain models built outside a traced graph run."""
    if not init_observability():
        return []
    try:
        from langfuse.langchain import CallbackHandler

        return [CallbackHandler()]
    except Exception:
        logger.exception("Langfuse callback unavailable; continuing without tracing")
        return []


def update_span_output(span: Any, output: Any) -> None:
    if span is None:
        return
    try:
        payload = trace_payload(output)
        span.update(output=payload)
    except Exception:
        logger.exception("Langfuse span output update failed")


def trace_payload(value: Any) -> Any:
    from pydantic_core import to_jsonable_python
    from app.guardrails.policy import redact_structure

    return redact_structure(to_jsonable_python(value, fallback=str))[0]


@contextmanager
def observed_span(name: str, *, session_id: str | None = None, tags: list[str] | None = None, input: Any = None, **metadata: Any):
    """Named Langfuse span for a non-LangGraph step; no-op when tracing is off."""
    if not init_observability():
        yield None
        return
    inherited = _llm_context.get() or {}
    context: dict[str, Any] = {"generation_name": name, "trace_name": inherited.get("trace_name", name)}
    if session_id or inherited.get("session_id"):
        context["session_id"] = session_id or inherited["session_id"]
    if tags or inherited.get("tags"):
        context["tags"] = [*(inherited.get("tags") or []), *(tags or [])]
    token = _llm_context.set(context)
    try:
        try:
            from langfuse import get_client, propagate_attributes

            manager = get_client().start_as_current_observation(
                name=name, input=trace_payload(input),
                metadata={k: v for k, v in metadata.items() if v is not None},
            )
        except Exception:
            logger.exception("Langfuse span unavailable; continuing without a span")
            yield None
            return
        with manager as span:
            with propagate_attributes(
                trace_name=context["trace_name"], session_id=context.get("session_id"),
                tags=context.get("tags"),
            ):
                try:
                    yield span
                except Exception as error:
                    span.update(level="ERROR", status_message=str(error)[:500])
                    raise
    finally:
        _llm_context.reset(token)


def flush_observability() -> None:
    if not _initialized:
        return
    try:
        from langfuse import get_client

        get_client().flush()
    except Exception:
        logger.exception("Langfuse flush failed")
