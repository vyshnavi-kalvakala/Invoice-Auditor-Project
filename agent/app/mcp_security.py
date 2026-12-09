import os

from mcp.server.transport_security import TransportSecuritySettings


def transport_security() -> TransportSecuritySettings:
    configured = os.getenv(
        "MCP_ALLOWED_HOSTS",
        "localhost,localhost:*,127.0.0.1,127.0.0.1:*,agent,agent:*",
    )
    hosts = [item.strip() for item in configured.split(",") if item.strip()]
    return TransportSecuritySettings(allowed_hosts=hosts)
