import importlib.util
import unittest


ADK_AVAILABLE = importlib.util.find_spec("google.adk") is not None

if ADK_AVAILABLE:
    from app.translator_agent.agent import translator_a2a_app, root_agent


@unittest.skipUnless(ADK_AVAILABLE, "google-adk[a2a] is not installed")
class TranslatorAdkTests(unittest.IsolatedAsyncioTestCase):
    async def test_a2a_routes_are_registered_under_translator_prefix(self):
        async with translator_a2a_app.router.lifespan_context(
            translator_a2a_app
        ):
            paths = {
                getattr(route, "path", "")
                for route in translator_a2a_app.routes
            }
        self.assertIn("/a2a/translator", paths)
        self.assertTrue(any(
            path.startswith("/a2a/translator/.well-known/")
            for path in paths
        ))

    async def test_translator_is_prompted_llm_agent_with_tool(self):
        self.assertEqual(root_agent.name, "translator_agent")
        self.assertIn("Always call translate_invoice", root_agent.instruction)
        self.assertTrue(root_agent.tools)


if __name__ == "__main__":
    unittest.main()
