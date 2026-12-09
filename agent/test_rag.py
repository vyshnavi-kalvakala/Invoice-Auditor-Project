from app.rag_graph.processing_graph import build_rag_query_graph

graph = build_rag_query_graph()

print(graph.get_graph().draw_ascii())

result = graph.invoke({
    "query" : "What are the total amount in the invoice ",
})

print(result)

