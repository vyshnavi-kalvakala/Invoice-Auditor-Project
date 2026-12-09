import os
import unittest
from unittest.mock import MagicMock, patch

import httpx

from app.orchestrator_agent.registry import (
    AgentBinding, AgentDiscoveryError, AgentRegistry, advertised_rpc_endpoints,
)


class AgentRegistryTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {"INTERNAL_API_TOKEN": "test-token-0123456789abcdef"})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.binding = AgentBinding(
            "extractor", "invoice_extraction", "http://agent/a2a/extractor",
            "http://agent/a2a/extractor/.well-known/agent-card.json",
        )
        self.card = {
            "name": "extractor_agent", "url": self.binding.endpoint,
            "description": "Extract invoice text",
            "skills": [{"id": "extract", "name": "Extraction", "description": "Extract text"}],
        }
        self.factory = MagicMock()
        self.response = self.factory.return_value.__enter__.return_value.get.return_value
        self.response.json.return_value = self.card
        self.registry = AgentRegistry([self.binding], client_factory=self.factory)

    def test_discovers_skills_and_caches_card(self):
        self.assertEqual(self.registry.discover("invoice_extraction")[0]["name"], "extractor_agent")
        self.assertEqual(self.registry.resolve("invoice_extraction", "extractor"), self.binding)
        self.factory.return_value.__enter__.return_value.get.assert_called_once_with(self.binding.card_url)
        self.assertFalse(self.factory.call_args.kwargs["follow_redirects"])

    def test_rejects_card_endpoint_substitution(self):
        self.card["url"] = "http://untrusted/invoice"
        with self.assertRaises(AgentDiscoveryError):
            self.registry.discover("invoice_extraction")

    def test_discovers_interface_based_card(self):
        self.card.pop("url")
        self.card["supportedInterfaces"] = [{"url": self.binding.endpoint, "protocolBinding": "JSONRPC"}]
        self.assertEqual(self.registry.resolve("invoice_extraction", "extractor"), self.binding)

    def test_rejects_unsupported_transport(self):
        self.card["preferredTransport"] = "GRPC"
        with self.assertRaises(AgentDiscoveryError):
            self.registry.discover("invoice_extraction")

    def test_rejects_agent_for_different_capability(self):
        with self.assertRaises(AgentDiscoveryError):
            self.registry.resolve("business_validation", "extractor")

    def test_expired_card_is_refetched(self):
        self.registry.ttl = 0
        self.registry.discover("invoice_extraction")
        self.registry.discover("invoice_extraction")
        self.assertEqual(self.factory.return_value.__enter__.return_value.get.call_count, 2)

    def test_discovers_multiple_approved_agents_for_same_capability(self):
        alternate = AgentBinding(
            "alternate-extractor", "invoice_extraction", self.binding.endpoint, self.binding.card_url,
        )
        registry = AgentRegistry([self.binding, alternate], client_factory=self.factory)
        self.assertEqual(len(registry.discover("invoice_extraction")), 2)
        self.assertEqual(registry.resolve("invoice_extraction", "alternate-extractor"), alternate)

    def test_rejects_cross_origin_card_fetch(self):
        binding = AgentBinding("bad", "invoice_extraction", self.binding.endpoint, "http://other/card")
        with self.assertRaises(AgentDiscoveryError):
            AgentRegistry([binding])


class GeneratedAgentCardTests(unittest.IsolatedAsyncioTestCase):
    async def test_adk_publishes_expected_card_shape_and_route(self):
        from app.extractor_agent.agent import extractor_a2a_app

        async with extractor_a2a_app.router.lifespan_context(extractor_a2a_app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=extractor_a2a_app), base_url="http://agent:8000",
            ) as client:
                response = await client.get("/a2a/extractor/.well-known/agent-card.json")
        self.assertEqual(response.status_code, 200)
        card = response.json()
        self.assertEqual(card["name"], "extractor_agent")
        self.assertTrue(any(endpoint.endswith("/a2a/extractor") for endpoint in advertised_rpc_endpoints(card)))
        self.assertTrue(card["skills"])
        for skill in card["skills"]:
            self.assertTrue(all(isinstance(skill[field], str) for field in ("id", "name", "description")))


if __name__ == "__main__":
    unittest.main()