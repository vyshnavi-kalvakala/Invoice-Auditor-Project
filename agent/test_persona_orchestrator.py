import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from google.adk.models.llm_response import LlmResponse
from google.adk.models.base_llm import BaseLlm
from google.adk.runners import InMemoryRunner
from google.adk.agents.run_config import RunConfig
from google.genai import types

from app.agent_model import TOOL_RESULT_STATE_KEY
from app.contracts.a2a import AgentRequest, AgentResponse
from app.contracts.business_validation import BusinessValidationResult
from app.contracts.extraction import ExtractionResult
from app.contracts.invoice import StructuredInvoice
from app.contracts.orchestration import OrchestrationRequest
from app.contracts.reporting import ReportingResult
from app.contracts.structuring import StructuringResult
from app.contracts.translation import TranslationResult
from app.orchestrator_agent.agent import (
    RUN_STATE_KEY,
    discover_agents,
    enforce_terminal_response,
    execute_capability,
    full_responses,
    root_agent,
    start_invoice_workflow,
)
from app.orchestrator_agent.service import MainOrchestrator


class ScriptedCoordinator(BaseLlm):
    model: str = "scripted-coordinator"
    commands: list[dict]
    calls: int = 0

    async def generate_content_async(self, llm_request, stream=False):
        command = self.commands[self.calls]
        self.calls += 1
        yield LlmResponse(content=types.Content(
            role="model", parts=[types.Part(function_call=types.FunctionCall(**command))],
        ))


class PersonaOrchestratorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.request = AgentRequest[OrchestrationRequest](
            task_id="persona-test", correlation_id="persona-correlation", thread_id="invoice-thread",
            requesting_agent="invoice_monitor",
            payload=OrchestrationRequest(file_path="/app/data/invoice.pdf", file_checksum="a" * 64),
        )
        self.context = SimpleNamespace(state={})
        prepared = {
            "file_path": "/app/data/invoice.pdf", "file_checksum": "a" * 64,
            "metadata": {"invoice_id": "invoice-1"},
        }
        self.prepare = patch("app.orchestrator_agent.service.prepare_invoice", return_value=prepared)
        self.prepare.start()
        self.addCleanup(self.prepare.stop)
        self.results = {
            "invoice_extraction": ExtractionResult(
                raw_text="Invoice 1", extraction_method="pdfplumber", file_path=prepared["file_path"],
            ),
            "invoice_translation": TranslationResult(
                source_language="en", translated_text="Invoice 1", translation_confidence=1,
                translation_was_performed=False,
            ),
            "invoice_structuring": StructuringResult(invoice_data=StructuredInvoice(invoice_number="1")),
            "business_validation": BusinessValidationResult(validation_status="passed", recommendation="approve"),
            "audit_reporting": ReportingResult(
                report={}, report_json_path="/app/report.json", report_html_path="/app/report.html",
            ),
        }
        clients = {}
        for capability, method, class_name in (
            ("invoice_extraction", "extract", "ExtractorA2AClient"),
            ("invoice_translation", "translate", "TranslatorA2AClient"),
            ("invoice_structuring", "structure", "StructuringA2AClient"),
            ("business_validation", "validate", "BusinessValidationA2AClient"),
            ("audit_reporting", "report", "ReportingA2AClient"),
        ):
            client = Mock()

            def respond(request, selected=capability):
                result = self.results[selected]
                return AgentResponse[type(result)](
                    task_id=request.task_id, correlation_id=request.correlation_id,
                    status="completed", result=result,
                )

            getattr(client, method).side_effect = respond
            clients[capability] = client
            patcher = patch(f"app.orchestrator_agent.service.{class_name}", return_value=client)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.downstream = Mock()
        self.downstream.invoke.side_effect = lambda state: {**state, "invoice_id": "persisted-invoice"}
        self.registry = Mock()
        self.registry.discover.side_effect = lambda capability: [{
            "agent_id": capability + "-agent", "description": "Specialist", "skills": [{"id": capability}],
        }]
        self.registry.resolve.side_effect = lambda capability, agent_id: SimpleNamespace(endpoint="http://approved/agent")
        self.orchestrator = MainOrchestrator(
            extractor=clients["invoice_extraction"], translator=clients["invoice_translation"],
            structurer=clients["invoice_structuring"], validator=clients["business_validation"],
            reporter=clients["audit_reporting"], downstream_graph=self.downstream, registry=self.registry,
        )
        self.build = patch("app.orchestrator_agent.agent.build_main_orchestrator", return_value=self.orchestrator)
        self.build.start()
        self.addCleanup(self.build.stop)
        self.checkpoints = {}
        self.store = Mock()
        self.store.load.side_effect = lambda key: json.loads(self.checkpoints[key]) if key in self.checkpoints else None
        self.store.save.side_effect = lambda key, run: self.checkpoints.__setitem__(key, json.dumps(run, default=str))
        self.store.delete.side_effect = lambda key: self.checkpoints.pop(key, None)
        store_patch = patch("app.orchestrator_agent.agent.workflow_store", self.store)
        store_patch.start()
        self.addCleanup(store_patch.stop)
        self.addCleanup(full_responses.pop, self.request.task_id, None)

    async def run_workflow(self):
        response = json.loads(await start_invoice_workflow(self.request.model_dump_json(), self.context))
        while "eligible_capabilities" in response:
            capability = response["eligible_capabilities"][0]
            discovered = json.loads(await discover_agents(capability, self.context))
            agent_id = discovered["agents"][0]["agent_id"]
            response = json.loads(await execute_capability(capability, agent_id, self.context))
        return response

    async def test_persona_tools_discover_dispatch_and_complete(self):
        response = await self.run_workflow()
        self.assertEqual(response["status"], "completed")
        self.assertEqual(self.registry.discover.call_count, 5)
        self.assertEqual(self.registry.resolve.call_count, 5)
        stored = full_responses[self.request.task_id].result.state
        self.assertEqual(stored["invoice_id"], "persisted-invoice")
        self.assertEqual(len(stored["workflow_trace"]), 6)
        self.assertIn(TOOL_RESULT_STATE_KEY, self.context.state)

    async def test_cannot_execute_persistence_before_validation(self):
        await start_invoice_workflow(self.request.model_dump_json(), self.context)
        with self.assertLogs("app.orchestrator_agent.agent", level="ERROR"):
            response = json.loads(await execute_capability("invoice_persistence", "local", self.context))
        self.assertEqual(response["status"], "failed")
        self.downstream.invoke.assert_not_called()
        self.assertTrue(self.context.state[RUN_STATE_KEY]["failed"])

    async def test_specialist_failure_stops_without_persistence(self):
        with patch.object(self.orchestrator, "extract_invoice", side_effect=RuntimeError("unavailable")) as extract:
            with self.assertLogs("app.orchestrator_agent.agent", level="ERROR"):
                response = await self.run_workflow()
            self.assertEqual(response["status"], "failed")
            await execute_capability("invoice_extraction", "invoice_extraction-agent", self.context)
            extract.assert_called_once()
        self.downstream.invoke.assert_not_called()

    async def test_manual_review_is_persisted_without_approval(self):
        self.results["business_validation"] = BusinessValidationResult(
            validation_status="partial", recommendation="manual_review",
        )
        response = await self.run_workflow()
        self.assertEqual(response["status"], "completed")
        state = self.downstream.invoke.call_args.args[0]
        self.assertTrue(state["human_review_required"])
        self.assertEqual(state["approval_status"], "pending_review")
        self.assertEqual(state["validation_result"]["recommendation"], "manual_review")

    async def test_early_model_success_is_replaced_with_failure(self):
        await start_invoice_workflow(self.request.model_dump_json(), self.context)
        response = enforce_terminal_response(self.context, LlmResponse(
            content=types.Content(role="model", parts=[types.Part(text='{"status":"completed"}')]),
        ))
        self.assertEqual(json.loads(response.content.parts[0].text)["status"], "failed")
        self.downstream.invoke.assert_not_called()

    async def test_duplicate_terminal_execution_does_not_repeat_persistence(self):
        await self.run_workflow()
        response = json.loads(await execute_capability("invoice_persistence", "local", self.context))
        self.assertEqual(response["status"], "completed")
        self.downstream.invoke.assert_called_once()

    async def test_adk_runner_completes_multiple_tool_turns(self):
        commands = [{"name": "start_invoice_workflow", "args": {"request_json": self.request.model_dump_json()}}]
        for step in self.orchestrator.policy.steps:
            capability = step.capability
            commands.extend([
                {"name": "discover_agents", "args": {"capability": capability}},
                {"name": "execute_capability", "args": {
                    "capability": capability,
                    "agent_id": "local" if capability == "invoice_persistence" else capability + "-agent",
                }},
            ])
        model = ScriptedCoordinator(commands=commands)
        runner = InMemoryRunner(agent=root_agent.model_copy(update={"model": model}), app_name="persona-test")
        session = await runner.session_service.create_session(app_name="persona-test", user_id="tester")
        events = [event async for event in runner.run_async(
            user_id="tester", session_id=session.id,
            new_message=types.Content(role="user", parts=[types.Part(text=self.request.model_dump_json())]),
            run_config=RunConfig(max_llm_calls=30),
        )]
        final = next(event for event in reversed(events) if event.is_final_response())
        self.assertEqual(json.loads(final.content.parts[0].text)["status"], "completed")
        self.assertEqual(model.calls, len(commands))
        self.downstream.invoke.assert_called_once()

    @patch("app.orchestrator_agent.orchestrator_client.send_specialist_request")
    def test_caller_rejects_unverified_model_success(self, send):
        from app.contracts.orchestration import OrchestrationResult
        from app.orchestrator_agent.agent_service import OrchestrationAgentResponse
        from app.orchestrator_agent.orchestrator_client import OrchestratorA2AClient

        send.return_value = OrchestrationAgentResponse(
            task_id="fabricated-completion", correlation_id="correlation",
            status="completed", result=OrchestrationResult(state={}),
        )
        with self.assertRaisesRegex(RuntimeError, "policy-verified"):
            OrchestratorA2AClient().invoke({"file_path": "/app/invoice.pdf", "file_checksum": "a" * 64})

    def test_pipeline_tool_is_no_longer_exposed(self):
        tools = {tool.__name__ for tool in root_agent.tools}
        self.assertNotIn("run_invoice_pipeline", tools)
        self.assertTrue({"discover_agents", "execute_capability", "start_invoice_workflow"} <= tools)


class DurableWorkflowTests(PersonaOrchestratorTests):
    async def test_repeated_capability_is_idempotent(self):
        await start_invoice_workflow(self.request.model_dump_json(), self.context)
        await execute_capability("invoice_extraction", "invoice_extraction-agent", self.context)
        status = json.loads(await execute_capability("invoice_extraction", "invoice_extraction-agent", self.context))
        self.assertFalse(status["failed"])
        self.assertEqual(status["completed"], ["invoice_extraction"])
        self.orchestrator.extractor.extract.assert_called_once()

    async def test_resumes_from_checkpoint_after_restart(self):
        await start_invoice_workflow(self.request.model_dump_json(), self.context)
        await execute_capability("invoice_extraction", "invoice_extraction-agent", self.context)
        self.assertIn("a" * 64, self.checkpoints)
        self.context = SimpleNamespace(state={})
        status = json.loads(await start_invoice_workflow(self.request.model_dump_json(), self.context))
        self.assertEqual(status["completed"], ["invoice_extraction"])
        self.assertEqual(status["eligible_capabilities"], ["invoice_translation"])

    async def test_checkpoint_removed_on_completion(self):
        await self.run_workflow()
        self.assertNotIn("a" * 64, self.checkpoints)

    async def test_input_required_pauses_and_keeps_checkpoint(self):
        await start_invoice_workflow(self.request.model_dump_json(), self.context)
        await execute_capability("invoice_extraction", "invoice_extraction-agent", self.context)
        self.orchestrator.translator.translate.side_effect = lambda request: AgentResponse[TranslationResult](
            task_id=request.task_id, correlation_id=request.correlation_id, status="input_required",
        )
        response = json.loads(await execute_capability("invoice_translation", "invoice_translation-agent", self.context))
        self.assertEqual(response["status"], "input_required")
        saved = json.loads(self.checkpoints["a" * 64])
        self.assertEqual(saved["completed"], ["invoice_extraction"])
        self.assertFalse(saved["failed"])

    async def test_deadline_stops_workflow(self):
        await start_invoice_workflow(self.request.model_dump_json(), self.context)
        self.context.state[RUN_STATE_KEY]["started_at"] -= 10_000
        with self.assertLogs("app.orchestrator_agent.agent", level="ERROR"):
            response = json.loads(await execute_capability("invoice_extraction", "invoice_extraction-agent", self.context))
        self.assertEqual(response["status"], "failed")


class TaskStateTests(unittest.TestCase):
    def test_working_task_is_polled_not_resubmitted(self):
        from app.orchestrator_agent.a2a_client import settle_task

        client = Mock()
        client.post.return_value.json.return_value = {"result": {"id": "t1", "status": {"state": "completed"}}}
        working = {"result": {"id": "t1", "status": {"state": "working"}}}
        with patch("app.orchestrator_agent.a2a_client.time.sleep"):
            settled = settle_task(client, "http://approved/agent", working, wait_seconds=30)
        self.assertEqual(settled["result"]["status"]["state"], "completed")
        self.assertEqual(client.post.call_args.kwargs["json"]["method"], "tasks/get")

    def test_input_required_is_not_retried(self):
        from app.orchestrator_agent.a2a_client import A2AInputRequired, settle_task

        with self.assertRaises(A2AInputRequired):
            settle_task(Mock(), "http://approved/agent", {"result": {"status": {"state": "input-required"}}}, wait_seconds=1)


if __name__ == "__main__":
    unittest.main()