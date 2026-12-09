import importlib.util
import unittest


ADK_AVAILABLE = importlib.util.find_spec("google.adk") is not None

if ADK_AVAILABLE:
    from app.extractor_agent.agent import extractor_a2a_app, root_agent


@unittest.skipUnless(ADK_AVAILABLE, "google-adk[a2a] is not installed")
class ExtractorAdkTests(unittest.IsolatedAsyncioTestCase):
    async def test_a2a_routes_are_registered_under_extractor_prefix(self):
        async with extractor_a2a_app.router.lifespan_context(extractor_a2a_app):
            paths = {
                getattr(route, "path", "")
                for route in extractor_a2a_app.routes
            }

        self.assertIn("/a2a/extractor", paths)
        self.assertTrue(
            any(
                path.startswith("/a2a/extractor/.well-known/")
                for path in paths
            )
        )

    async def test_extractor_is_prompted_llm_agent_with_tool(self):
        self.assertEqual(root_agent.name, "extractor_agent")
        self.assertIn("Always call extract_invoice", root_agent.instruction)
        self.assertTrue(root_agent.tools)


if __name__ == "__main__":
    unittest.main()
