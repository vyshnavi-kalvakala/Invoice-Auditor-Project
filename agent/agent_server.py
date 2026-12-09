"""Serve exactly one A2A specialist and its MCP tool server; selected by AGENT_NAME."""

import os
from contextlib import asynccontextmanager
from importlib import import_module

from fastapi import FastAPI

from app.observability import flush_observability, init_observability
from app.security.internal_auth import InternalAuthMiddleware, require_internal_token
from app.logging_setup import configure_logging

# name -> (package, A2A app, MCP server, MCP HTTP app, MCP mount path)
AGENTS = {
    "extractor": ("app.extractor_agent", "extractor_a2a_app", "extractor_mcp_server", "extractor_mcp_http_app", "/mcp/extractor"),
    "translator": ("app.translator_agent", "translator_a2a_app", "translator_mcp_server", "translator_mcp_http_app", "/mcp/translator"),
    "structurer": ("app.structuring_agent", "structuring_a2a_app", "structuring_mcp_server", "structuring_mcp_http_app", "/mcp/structurer"),
    "validator": ("app.business_validation_agent", "business_validation_a2a_app", "validation_mcp_server", "validation_mcp_http_app", "/mcp/validator"),
    "reporter": ("app.reporting_agent", "reporting_a2a_app", "reporting_mcp_server", "reporting_mcp_http_app", "/mcp/reporter"),
    "human-audit": ("app.humanaudit", "human_audit_a2a_app", "human_audit_mcp_server", "human_audit_mcp_http_app", "/mcp/human-audit"),
    "rag": ("app.rag_agent", "rag_a2a_app", "rag_mcp_server", "rag_mcp_http_app", "/mcp/rag"),
}


def create_app(name: str) -> FastAPI:
    package, a2a_name, server_name, http_name, mcp_path = AGENTS[name]
    a2a_app = getattr(import_module(f"{package}.agent"), a2a_name)
    mcp_module = import_module(f"{package}.mcp_tool_server.server")
    mcp_server = getattr(mcp_module, server_name)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_observability()
        async with mcp_server.session_manager.run():
            async with a2a_app.router.lifespan_context(a2a_app):
                # to_a2a adds its routes during its lifespan, so copy them only now.
                app.router.routes.extend(a2a_app.routes)
                yield
        flush_observability()

    require_internal_token()
    app = FastAPI(title=f"{name} A2A agent", lifespan=lifespan)
    app.add_middleware(InternalAuthMiddleware)
    app.mount(mcp_path, getattr(mcp_module, http_name))

    @app.get("/health/live")
    def liveness():
        return {"status": "alive", "agent": name}

    return app


app = create_app(os.environ["AGENT_NAME"])
configure_logging()
