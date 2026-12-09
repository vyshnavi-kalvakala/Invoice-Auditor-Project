import importlib.util
import unittest


ADK_AVAILABLE = importlib.util.find_spec("google.adk") is not None

if ADK_AVAILABLE:
    from app.business_validation_agent.agent import (
        business_validation_a2a_app,
        root_agent as validator_agent,
    )
    from app.orchestrator_agent.agent import (
        orchestrator_a2a_app,
        root_agent as orchestrator_agent,
    )
    from app.humanaudit.agent import (
        human_audit_a2a_app,
        root_agent as human_audit_agent,
    )
    from app.reporting_agent.agent import (
        reporting_a2a_app,
        root_agent as reporting_agent,
    )
    from app.structuring_agent.agent import (
        structuring_a2a_app,
        root_agent as structuring_agent,
    )


@unittest.skipUnless(ADK_AVAILABLE, "google-adk[a2a] is not installed")
class NewSpecialistAdkRouteTests(unittest.IsolatedAsyncioTestCase):
    async def assert_route(self, application, rpc_path):
        async with application.router.lifespan_context(application):
            paths = {
                getattr(route, "path", "")
                for route in application.routes
            }
        self.assertIn(rpc_path, paths)
        self.assertTrue(any(
            path.startswith(f"{rpc_path}/.well-known/")
            for path in paths
        ))

    async def test_structuring_routes(self):
        await self.assert_route(structuring_a2a_app, "/a2a/structurer")

    async def test_business_validation_routes(self):
        await self.assert_route(
            business_validation_a2a_app,
            "/a2a/validator",
        )

    async def test_reporting_routes(self):
        await self.assert_route(reporting_a2a_app, "/a2a/reporter")

    async def test_orchestrator_routes(self):
        await self.assert_route(orchestrator_a2a_app, "/a2a/orchestrator")

    async def test_human_audit_routes(self):
        await self.assert_route(human_audit_a2a_app, "/a2a/human-audit")

    async def test_agents_have_role_instructions_and_tools(self):
        expected = [
            (structuring_agent, "Always call structure_invoice"),
            (validator_agent, "Always call validate_invoice"),
            (reporting_agent, "Always call generate_report"),
            (orchestrator_agent, "call start_invoice_workflow"),
            (human_audit_agent, "Call run_human_audit exactly once"),
        ]
        for agent, instruction in expected:
            self.assertIn(instruction, agent.instruction)
            self.assertTrue(agent.tools)


if __name__ == "__main__":
    unittest.main()
