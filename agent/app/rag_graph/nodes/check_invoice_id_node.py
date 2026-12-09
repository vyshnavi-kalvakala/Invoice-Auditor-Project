from langgraph.types import Command
from typing import Literal
from app.rag_graph.state import RagState


def check_invoice_id_node(state: RagState) -> Command[Literal["__end__","structured_node","open_ended_node"]]:
    query_type = state.get("query_type")
    intent = state.get("structured_intent")
    invoice_id = state.get("invoice_id")
    
    if query_type != "structured":
        return Command(goto="open_ended_node")

    if intent in {"vendor_list", "tax_total_by_year"}:
        return Command(goto="structured_node")

    if intent == "invoice_lookup" and not invoice_id:
        return Command(
            goto="__end__",
            update={
                "answer": (
                    "Please provide an invoice ID, either in the question "
                    "or as a filter."
                )
            },
        )

    return Command(goto="structured_node")