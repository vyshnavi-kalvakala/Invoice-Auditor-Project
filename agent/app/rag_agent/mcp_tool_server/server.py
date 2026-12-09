import asyncio
from typing import Any

from mcp.server import MCPServer
from langgraph.types import Command
from pydantic_core import to_jsonable_python

from app.mcp_security import transport_security
from app.observability import observed_span, update_span_output
from app.rag.index_documents import delete_invoice_documents, index_invoice_documents
from app.rag_agent.guards import guard_answer, guard_rewritten_query, scrub_retrieved, scrub_structured
from app.rag_graph.nodes.check_invoice_id_node import check_invoice_id_node
from app.rag_graph.nodes.classify_query import classify_node
from app.rag_graph.nodes.evaluate_ragas import evaluate_ragas
from app.rag_graph.nodes.generate_answer import generate_answer
from app.rag_graph.nodes.rerank_and_augment import rerank_and_augment
from app.rag_graph.nodes.retrieve_qdrant_documents import retrieve_qdrant_documents
from app.rag_graph.nodes.rewrite_query import rewrite_query
from app.rag_graph.nodes.structured_node import structured_node


rag_mcp_server = MCPServer(
    name="invoice-rag-tools",
    title="Invoice RAG MCP Tools",
    description="Vector indexing, retrieval, ranking, synthesis and evaluation tools owned by the RAG Agent.",
)


async def _run(step, state: dict[str, Any], guard=None) -> dict[str, Any]:
    # Steps call Bedrock/Qdrant synchronously, so keep them off the event loop.
    def traced_step(current):
        with observed_span(
            f"rag:{step.__name__}", session_id=current.get("session_id"),
            tags=["rag-query"], invoice_id=current.get("invoice_id"),
            retry_count=current.get("retry_count"), input=current,
        ) as span:
            result = _prepare_update(step, current, step(current), guard)
            update_span_output(span, result)
            return result

    return await asyncio.to_thread(traced_step, state)


def _prepare_update(step, state, update, guard):
    if isinstance(update, Command):
        goto = update.goto
        if not isinstance(goto, str):
            goto = list(goto or ())
            if not all(isinstance(target, str) for target in goto):
                raise TypeError(f"{step.__name__} returned an unsupported goto target")
        changes = update.update or {}
        if not isinstance(changes, dict):
            raise TypeError(f"{step.__name__} returned a non-dict Command update")
        changes.pop("messages", None)
        return {"__command__": {"update": to_jsonable_python(changes, fallback=str), "goto": goto}}
    if not isinstance(update, dict):
        raise TypeError(f"{step.__name__} must return a dictionary")
    update.pop("messages", None)
    if guard is not None:
        update = guard(state, update)
    return to_jsonable_python(update, fallback=str)


@rag_mcp_server.tool(
    name="query_classifier",
    description="Classify a question as structured (SQL) or open-ended (vector search).",
    structured_output=True,
)
async def query_classifier_tool(state: dict[str, Any]) -> dict[str, Any]:
    return await _run(classify_node, state)


@rag_mcp_server.tool(
    name="invoice_scope_checker",
    description="Validate or resolve the invoice a question refers to.",
    structured_output=True,
)
async def invoice_scope_checker_tool(state: dict[str, Any]) -> dict[str, Any]:
    return await _run(check_invoice_id_node, state)


@rag_mcp_server.tool(
    name="structured_retriever",
    description="Answer structured questions directly from PostgreSQL.",
    structured_output=True,
)
async def structured_retriever_tool(state: dict[str, Any]) -> dict[str, Any]:
    return await _run(structured_node, state, scrub_structured)


@rag_mcp_server.tool(
    name="semantic_retriever",
    description="Embed the query and run a similarity search over the Qdrant index.",
    structured_output=True,
)
async def semantic_retriever_tool(state: dict[str, Any]) -> dict[str, Any]:
    return await _run(retrieve_qdrant_documents, state, scrub_retrieved)


@rag_mcp_server.tool(
    name="chunk_ranker",
    description="Re-rank retrieved chunks and assemble the augmented context.",
    structured_output=True,
)
async def chunk_ranker_tool(state: dict[str, Any]) -> dict[str, Any]:
    return await _run(rerank_and_augment, state)


@rag_mcp_server.tool(
    name="response_synthesizer",
    description="Generate an answer from the query and the retrieved context.",
    structured_output=True,
)
async def response_synthesizer_tool(state: dict[str, Any]) -> dict[str, Any]:
    return await _run(generate_answer, state, guard_answer)


@rag_mcp_server.tool(
    name="rag_evaluator",
    description="Score an answer on answer relevance, context relevance and groundedness.",
    structured_output=True,
)
async def rag_evaluator_tool(state: dict[str, Any]) -> dict[str, Any]:
    return await _run(evaluate_ragas, state)


@rag_mcp_server.tool(
    name="query_rewriter",
    description="Rewrite a query using the evaluator's feedback before retrying retrieval.",
    structured_output=True,
)
async def query_rewriter_tool(state: dict[str, Any]) -> dict[str, Any]:
    return await _run(rewrite_query, state, guard_rewritten_query)


@rag_mcp_server.tool(
    name="vector_indexer",
    description="Replace one invoice's documents in the Qdrant index with new embeddings.",
    structured_output=True,
)
async def vector_indexer_tool(
    invoice_id: str,
    translated_invoice_text: str,
    report_text: str,
    vendor: str | None = None,
    language: str = "unknown",
) -> dict[str, Any]:
    def index() -> Any:
        with observed_span(
            "rag:vector_indexer", session_id=invoice_id, tags=["rag-index"], vendor=vendor,
            input={
                "invoice_id": invoice_id, "translated_invoice_text": translated_invoice_text,
                "report_text": report_text, "vendor": vendor, "language": language,
            },
        ) as span:
            delete_invoice_documents(invoice_id)
            result = index_invoice_documents(
                invoice_id=invoice_id,
                translated_invoice_text=translated_invoice_text,
                report_text=report_text,
                vendor=vendor,
                language=language,
            )
            output = {"invoice_id": invoice_id, "result": to_jsonable_python(result, fallback=str)}
            update_span_output(span, output)
            return output

    return await asyncio.to_thread(index)


rag_mcp_http_app = rag_mcp_server.streamable_http_app(
    streamable_http_path="/",
    transport_security=transport_security(),
)
