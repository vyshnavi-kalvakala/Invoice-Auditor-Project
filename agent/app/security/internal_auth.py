"""Shared-secret bearer authentication for the agent's MCP and A2A endpoints."""

import hmac
import os
from contextlib import asynccontextmanager

# Agent Cards nested under /a2a use the same authentication as agent invocations.
PROTECTED_PREFIXES = ("/mcp", "/a2a")
MIN_TOKEN_LENGTH = 16


def require_internal_token() -> str:
    token = os.getenv("INTERNAL_API_TOKEN", "").strip()
    if len(token) < MIN_TOKEN_LENGTH:
        raise RuntimeError(
            f"INTERNAL_API_TOKEN must be set to a secret of at least {MIN_TOKEN_LENGTH} characters."
        )
    return token


def auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {require_internal_token()}"}


def _is_protected(path: str) -> bool:
    return any(path == prefix or path.startswith(prefix + "/") for prefix in PROTECTED_PREFIXES)


class InternalAuthMiddleware:
    """Reject calls to MCP and A2A paths that lack the internal bearer token."""

    def __init__(self, app):
        self.app = app
        self.expected = f"Bearer {require_internal_token()}".encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and _is_protected(scope["path"]):
            supplied = next(
                (value for name, value in scope["headers"] if name == b"authorization"), b"",
            )
            if not hmac.compare_digest(supplied, self.expected):
                body = b'{"detail":"Unauthorized"}'
                await send({
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode()),
                        (b"www-authenticate", b"Bearer"),
                    ],
                })
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


@asynccontextmanager
async def authenticated_mcp_client(url: str):
    """Connect an MCP client to one of this agent's tool servers with the bearer token."""
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared._httpx_utils import create_mcp_http_client

    async with create_mcp_http_client(headers=auth_headers()) as http_client:
        transport = streamable_http_client(url, http_client=http_client)
        async with Client(transport, raise_exceptions=True) as client:
            yield client
