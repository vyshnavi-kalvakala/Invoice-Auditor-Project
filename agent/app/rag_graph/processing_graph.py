from langgraph.graph import StateGraph, START, END
from langgraph.types import Command
from app.rag_agent.mcp_client import call_rag_tool_sync
from app.rag_graph.nodes.route_after_evaluation import route_after_evaluation
from app.rag_graph.state import RagState
from app.rag_graph.nodes.route_after_generation import route_after_generation
from app.rag_graph.nodes.prepare_retry_node import prepare_retry_node
from app.rag_graph.nodes.route_after_retry import route_after_retry
from app.rag_graph.nodes.finalize_low_confidence import finalize_low_confidence


def mcp_step(tool_name: str):
    """Graph node whose work is done by the named RAG MCP tool."""
    def step(state):
        result = call_rag_tool_sync(tool_name, state)
        command = result.get("__command__")
        if command is not None:
            return Command(update=command["update"], goto=command["goto"])
        return result
    step.__name__ = tool_name
    return step


def route_after_guarded_generation(state):
    # A withheld answer must not be evaluated and retried.
    if state.get("guardrail_blocked"):
        return "end"
    return route_after_generation(state)


def build_rag_query_graph(checkpointer=None):
    graph = StateGraph(state_schema=RagState)
    graph.add_node("classify_node", mcp_step("query_classifier"))
    graph.add_node(
        "check_invoice_id_node",
        mcp_step("invoice_scope_checker"),
        destinations=("structured_node", "open_ended_node", END),
    )
    graph.add_node("structured_node", mcp_step("structured_retriever"))
    graph.add_node("open_ended_node", mcp_step("semantic_retriever"))
    graph.add_node("rerank_and_augment", mcp_step("chunk_ranker"))
    graph.add_node("generate_answer", mcp_step("response_synthesizer"))
    graph.add_node("evaluate_ragas", mcp_step("rag_evaluator"))
    graph.add_node("prepare_retry", prepare_retry_node)
    graph.add_node("rewrite_query", mcp_step("query_rewriter"))
    graph.add_node("finalize_low_confidence", finalize_low_confidence)

    graph.add_edge(START,"classify_node")
    graph.add_edge("classify_node", "check_invoice_id_node")
    graph.add_edge("structured_node","generate_answer")
    graph.add_edge("open_ended_node", "rerank_and_augment")
    graph.add_edge("rerank_and_augment", "generate_answer")
    graph.add_conditional_edges(
        "generate_answer",
        route_after_guarded_generation,
        {"end": END, "evaluate_ragas": "evaluate_ragas"},
    )
    graph.add_conditional_edges(
        "evaluate_ragas",
        route_after_evaluation,
        {
            "end": END,
            "prepare_retry": "prepare_retry",
            "manual_review": "finalize_low_confidence",
        },
    )
    graph.add_conditional_edges("prepare_retry", route_after_retry, {"rewrite_query": "rewrite_query", "generate_answer": "generate_answer"})
    graph.add_edge("rewrite_query", "open_ended_node")
    graph.add_edge("finalize_low_confidence", END)
    return graph.compile(checkpointer=checkpointer)
