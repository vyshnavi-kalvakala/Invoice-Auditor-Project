"""Agent Card discovery constrained by operator-approved capability bindings."""

import json
import os
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from app.security.internal_auth import auth_headers


class AgentDiscoveryError(RuntimeError):
    pass


@dataclass(frozen=True)
class AgentBinding:
    agent_id: str
    capability: str
    endpoint: str
    card_url: str


DEFAULT_AGENTS = {
    "invoice_extraction": ("extractor", "A2A_EXTRACTOR_URL"),
    "invoice_translation": ("translator", "A2A_TRANSLATOR_URL"),
    "invoice_structuring": ("structurer", "A2A_STRUCTURER_URL"),
    "business_validation": ("validator", "A2A_VALIDATOR_URL"),
    "audit_reporting": ("reporter", "A2A_REPORTER_URL"),
}


def advertised_rpc_endpoints(card):
    endpoints = set()
    legacy_url = card.get("url")
    if isinstance(legacy_url, str) and card.get("preferredTransport", "JSONRPC") == "JSONRPC":
        endpoints.add(legacy_url.rstrip("/"))
    interfaces = card.get("supportedInterfaces", [])
    if isinstance(interfaces, list):
        for interface in interfaces:
            if (
                isinstance(interface, dict)
                and interface.get("protocolBinding") == "JSONRPC"
                and isinstance(interface.get("url"), str)
            ):
                endpoints.add(interface["url"].rstrip("/"))
    return endpoints


class AgentRegistry:
    def __init__(self, bindings=None, ttl=300, client_factory=None):
        self.bindings = tuple(bindings if bindings is not None else self.configured_bindings())
        self.ttl = ttl
        self.client_factory = client_factory or httpx.Client
        self.cache = {}
        identities = [binding.agent_id for binding in self.bindings]
        if len(identities) != len(set(identities)):
            raise AgentDiscoveryError("Agent IDs must be unique")
        for binding in self.bindings:
            endpoint = urlsplit(binding.endpoint)
            card = urlsplit(binding.card_url)
            if (
                endpoint.scheme not in {"http", "https"} or not endpoint.netloc
                or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment
                or (card.scheme, card.netloc) != (endpoint.scheme, endpoint.netloc)
                or card.username or card.password or card.query or card.fragment
                or binding.capability not in DEFAULT_AGENTS
            ):
                raise AgentDiscoveryError("Invalid trusted Agent Card binding")

    @staticmethod
    def configured_bindings():
        configured = os.getenv("A2A_AGENT_REGISTRY_JSON")
        if configured:
            return [AgentBinding(**binding) for binding in json.loads(configured)]
        base_url = (
            f"{os.getenv('A2A_ADVERTISED_PROTOCOL', 'http')}://"
            f"{os.getenv('A2A_ADVERTISED_HOST', 'agent')}:"
            f"{os.getenv('A2A_ADVERTISED_PORT', '8000')}"
        )
        return [
            AgentBinding(
                agent_id=agent_id,
                capability=capability,
                endpoint=(endpoint := os.getenv(variable, f"{base_url}/a2a/{agent_id}").rstrip("/")),
                card_url=endpoint + "/.well-known/agent-card.json",
            )
            for capability, (agent_id, variable) in DEFAULT_AGENTS.items()
        ]

    def discover(self, capability):
        agents = []
        failures = []
        for binding in self.bindings:
            if binding.capability != capability:
                continue
            try:
                card = self.read_card(binding)
                agents.append({
                    "agent_id": binding.agent_id,
                    "capability": binding.capability,
                    "name": card["name"],
                    "description": card.get("description", ""),
                    "skills": card["skills"],
                })
            except (httpx.HTTPError, ValueError, KeyError, AgentDiscoveryError) as error:
                failures.append(type(error).__name__)
        if not agents:
            raise AgentDiscoveryError(f"No verified agent for {capability}: {', '.join(failures)}")
        return agents

    def resolve(self, capability, agent_id):
        for candidate in self.discover(capability):
            if candidate["agent_id"] == agent_id:
                return next(binding for binding in self.bindings if binding.agent_id == agent_id)
        raise AgentDiscoveryError("Selected agent is not approved for this capability")

    def read_card(self, binding):
        cached = self.cache.get(binding.agent_id)
        if cached and time.monotonic() - cached[0] < self.ttl:
            return cached[1]
        with self.client_factory(timeout=10, headers=auth_headers(), follow_redirects=False) as client:
            response = client.get(binding.card_url)
            response.raise_for_status()
            card = response.json()
        if not isinstance(card, dict) or not isinstance(card.get("name"), str):
            raise AgentDiscoveryError("Invalid Agent Card identity")
        skills = card.get("skills")
        if not isinstance(skills, list) or not skills or any(
            not isinstance(skill, dict)
            or not all(isinstance(skill.get(field), str) for field in ("id", "name", "description"))
            for skill in skills
        ):
            raise AgentDiscoveryError("Agent Card must publish valid skills")
        if binding.endpoint.rstrip("/") not in advertised_rpc_endpoints(card):
            raise AgentDiscoveryError("Agent Card endpoint does not match trusted configuration")
        self.cache[binding.agent_id] = (time.monotonic(), card)
        return card