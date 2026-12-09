import asyncio
from contextlib import contextmanager
from unittest.mock import Mock, patch

from app import observability


def test_observed_span_records_redacted_input_and_output():
    span = Mock()

    @contextmanager
    def manager(**kwargs):
        assert kwargs["input"] == {"query": "Contact [REDACTED EMAIL]"}
        yield span

    client = Mock()
    client.start_as_current_observation.side_effect = manager
    with patch.object(observability, "init_observability", return_value=True), patch(
        "langfuse.get_client", return_value=client
    ), patch.dict("os.environ", {"GUARDRAIL_REDACT_PII": "true"}):
        with observability.observed_span("rag:test", input={"query": "Contact user@example.com"}) as active:
            observability.update_span_output(active, {"answer": "user@example.com"})
    span.update.assert_called_once_with(output={"answer": "[REDACTED EMAIL]"})
    span.update_trace.assert_not_called()


def test_nested_span_does_not_overwrite_trace_payload():
    root = Mock()
    child = Mock()

    @contextmanager
    def manager(**kwargs):
        yield root if kwargs["name"] == "query" else child

    client = Mock()
    client.start_as_current_observation.side_effect = manager
    with patch.object(observability, "init_observability", return_value=True), patch(
        "langfuse.get_client", return_value=client
    ):
        with observability.observed_span("query", input={"query": "Invoice total?"}) as parent:
            with observability.observed_span("embed", input=["Invoice total?"]) as active:
                observability.update_span_output(active, {"dimensions": [2]})
            observability.update_span_output(parent, {"answer": "10"})
    child.update_trace.assert_not_called()
    root.update.assert_called_once_with(output={"answer": "10"})
    assert observability._llm_context.get() is None


def test_litellm_callback_uses_child_span_after_parent_ends():
    import os
    import litellm
    from datetime import datetime, timezone
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry import trace

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("tracing-test")
    with patch.object(observability, "_initialized", False), patch.object(
        observability, "is_enabled", return_value=True
    ), patch.object(litellm, "success_callback", []), patch.object(
        litellm, "failure_callback", []
    ), patch.object(observability, "_register_litellm_context_hook"), patch.dict(os.environ):
        assert observability.init_observability()
        callback = litellm.success_callback[0]
        assert callback is litellm.failure_callback[0]
        assert callback.config.skip_set_global is True
        parent = tracer.start_span("rag:classify_node")
        parent.end()
        context = trace.set_span_in_context(parent)
        now = datetime.now(timezone.utc)
        with patch.object(callback, "_get_span_context", return_value=(context, parent)), patch.object(
            callback, "get_tracer_to_use_for_request", return_value=tracer
        ), patch.object(callback, "set_attributes") as attributes, patch.object(
            callback, "_record_metrics"
        ), patch.object(callback, "_create_guardrail_span"), patch.object(
            callback, "_emit_semantic_logs"
        ):
            callback._handle_success({"litellm_params": {"metadata": {}}}, {}, now, now)
        assert attributes.call_args.args[0] is not parent
        spans = exporter.get_finished_spans()
        assert len(spans) == 2
        assert spans[1].parent.span_id == parent.get_span_context().span_id
    provider.shutdown()


def test_rag_step_records_final_guarded_result():
    from app.rag_agent.mcp_tool_server import server

    span = Mock()
    state = {"query": "Invoice total?", "session_id": "test-session"}

    @contextmanager
    def manager(*args, **kwargs):
        assert kwargs["input"] == state
        yield span

    def step(current):
        return {"answer": "raw", "messages": ["internal"]}

    def guard(current, update):
        assert "messages" not in update
        return {"answer": "guarded"}

    with patch.object(server, "observed_span", manager):
        result = asyncio.run(server._run(step, state, guard))
    assert result == {"answer": "guarded"}
    span.update.assert_called_once_with(output=result)


def test_rag_query_captures_final_response():
    from app.rag_agent import service
    from app.contracts.rag import RagQueryRequest, RagQueryResult

    span = Mock()
    payload = RagQueryRequest(query="Invoice total?")
    response = RagQueryResult(answer="10", cache_hit=True)

    @contextmanager
    def manager(*args, **kwargs):
        assert args == ("rag-query",)
        assert kwargs["input"] is payload
        yield span

    with patch.object(service, "observed_span", manager), patch.object(
        service, "_run_rag_query", return_value=response
    ):
        assert service.run_rag_query(payload) is response
    span.update.assert_called_once_with(output=response.model_dump(mode="json"))


def test_human_review_captures_workflow_and_step_payloads():
    from app.humanaudit import service

    spans = {}
    inputs = {}

    @contextmanager
    def manager(name, **kwargs):
        spans[name] = Mock()
        inputs[name] = kwargs["input"]
        yield spans[name]

    coordinator = service.HumanAuditCoordinator(validator=Mock(), reporter=Mock(), nodes={
        "load_invoice": lambda state: {"original_invoice": {"invoice_no": "INV-TEST"}},
        "save_feedback": lambda state: {"feedback_recorded": True},
    })
    with patch.object(service, "observed_span", manager):
        result = coordinator.invoke({"invoice_id": "test", "thread_id": "review-test"})
    assert inputs["human-audit-review"]["invoice_id"] == "test"
    assert spans["human-audit:save_feedback"].update.call_args.kwargs["output"]["feedback_recorded"] is True
    spans["human-audit-review"].update.assert_called_once_with(output=result)


def test_live_langfuse_trace_and_observation_payloads():
    import backoff
    import json
    import os
    import pytest
    import requests
    from datetime import datetime, timedelta, timezone
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry

    if os.getenv("RUN_LANGFUSE_SMOKE_TEST") != "true":
        pytest.skip("Live Langfuse smoke test is opt-in")
    query = {"query": "Synthetic invoice tracing check"}
    answer = {"answer": "Synthetic result", "cache_hit": False}
    with observability.observed_span("rag:tracing-smoke-test", input=query, tags=["tracing-test"]) as root:
        assert root is not None
        trace_id = root.trace_id
        with observability.observed_span("rag / embed", input={"texts": ["Synthetic text"]}) as child:
            observability.update_span_output(child, {"vector_count": 1, "dimensions": [2]})
        observability.update_span_output(root, answer)
    observability.flush_observability()
    with requests.Session() as session:
        session.auth = (os.environ["LANGFUSE_PUBLIC_KEY"], os.environ["LANGFUSE_SECRET_KEY"])
        session.mount("https://", HTTPAdapter(max_retries=Retry(
            total=6, backoff_factor=1, status_forcelist=[404], allowed_methods=["GET"],
        )))
        host = os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com").rstrip("/")
        now = datetime.now(timezone.utc)

        @backoff.on_predicate(backoff.expo, lambda result: not result["data"], max_time=60)
        def read_observations():
            response = session.get(f"{host}/api/public/v2/observations", params={
                "traceId": trace_id, "fields": "core,basic,io,trace_context",
                "fromStartTime": (now - timedelta(minutes=5)).isoformat(),
                "toStartTime": (now + timedelta(minutes=1)).isoformat(),
            }, timeout=20)
            response.raise_for_status()
            return response.json()

        recorded = read_observations()
    assert len(recorded["data"]) == 2, recorded
    observations = {item["name"]: item for item in recorded["data"]}
    assert "rag:tracing-smoke-test" in observations, recorded
    root = observations["rag:tracing-smoke-test"]
    assert json.loads(root["input"]) == query
    assert json.loads(root["output"]) == answer
    assert json.loads(observations["rag / embed"]["input"]) == {"texts": ["Synthetic text"]}
    assert json.loads(observations["rag / embed"]["output"]) == {"vector_count": 1, "dimensions": [2]}


def test_trace_output_failure_does_not_fail_processing():
    span = Mock()
    span.update.side_effect = RuntimeError("tracing unavailable")
    observability.update_span_output(span, {"answer": "ok"})


def test_embeddings_record_payload_and_preserve_vector_order():
    from app.rag import embeddings

    span = Mock()
    texts = ["Invoice total", "Vendor name"]

    @contextmanager
    def manager(*args, **kwargs):
        assert args == ("rag / embed",)
        assert kwargs["input"] == {"texts": texts, "model": embeddings.EMBEDDING_MODEL}
        yield span

    response = Mock(data=[
        {"index": 1, "embedding": [0.3, 0.4]},
        {"index": 0, "embedding": [0.1, 0.2]},
    ])
    with patch.object(embeddings, "observed_span", manager), patch.object(
        embeddings, "embedding", return_value=response
    ) as model:
        result = embeddings.embed_texts(texts)
    assert result == [[0.1, 0.2], [0.3, 0.4]]
    assert model.call_args.kwargs["input"] == texts
    assert model.call_args.kwargs["no-log"] is True
    span.update.assert_called_once_with(output={
        "model": embeddings.EMBEDDING_MODEL, "vector_count": 2, "dimensions": [2, 2],
    })


def test_empty_embedding_batch_skips_tracing_and_model():
    from app.rag import embeddings

    with patch.object(embeddings, "observed_span") as span, patch.object(embeddings, "embedding") as model:
        assert embeddings.embed_texts([]) == []
    span.assert_not_called()
    model.assert_not_called()


def test_embeddings_without_span_preserve_callback_logging():
    from app.rag import embeddings

    @contextmanager
    def manager(*args, **kwargs):
        yield None

    with patch.object(embeddings, "observed_span", manager), patch.object(
        embeddings, "embedding", return_value=Mock(data=[{"index": 0, "embedding": [0.1]}])
    ) as model:
        assert embeddings.embed_texts(["Invoice total"]) == [[0.1]]
    assert "no-log" not in model.call_args.kwargs


def test_rag_command_records_serialized_update():
    from app.rag_agent.mcp_tool_server import server
    from langgraph.types import Command

    span = Mock()

    @contextmanager
    def manager(*args, **kwargs):
        yield span

    def step(current):
        return Command(update={"retry_count": 1, "messages": ["internal"]}, goto="rewrite_query")

    with patch.object(server, "observed_span", manager):
        result = asyncio.run(server._run(step, {"query": "Invoice total?"}))
    assert result == {"__command__": {"update": {"retry_count": 1}, "goto": "rewrite_query"}}
    span.update.assert_called_once_with(output=result)


def test_indexing_records_input_and_result():
    from app.rag_agent.mcp_tool_server import server

    span = Mock()

    @contextmanager
    def manager(*args, **kwargs):
        assert kwargs["input"]["translated_invoice_text"] == "Invoice total: 10"
        assert kwargs["input"]["report_text"] == "Approved"
        yield span

    with patch.object(server, "observed_span", manager), patch.object(
        server, "delete_invoice_documents"
    ), patch.object(server, "index_invoice_documents", return_value={"chunks": 2}):
        result = asyncio.run(server.vector_indexer_tool("invoice-test", "Invoice total: 10", "Approved"))
    assert result == {"invoice_id": "invoice-test", "result": {"chunks": 2}}
    span.update.assert_called_once_with(output=result)