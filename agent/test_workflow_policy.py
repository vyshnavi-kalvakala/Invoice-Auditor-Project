import unittest

from app.orchestrator_agent.workflow import (
    INPUT_DEPENDENCIES,
    WorkflowPolicy,
    WorkflowPolicyError,
)


class WorkflowPolicyTests(unittest.TestCase):
    def document(self):
        return {"workflow": {
            "name": "invoice_processing", "version": "1",
            "steps": [{"capability": capability} for capability in INPUT_DEPENDENCIES],
        }}

    def test_only_extraction_is_initially_eligible(self):
        policy = WorkflowPolicy.from_mapping(self.document())
        self.assertEqual(policy.eligible(set()), ["invoice_extraction"])

    def test_cannot_skip_dependencies_even_when_configuration_omits_them(self):
        policy = WorkflowPolicy.from_mapping(self.document())
        with self.assertRaisesRegex(WorkflowPolicyError, "not eligible"):
            policy.authorize("invoice_persistence", set())

    def test_successful_steps_unlock_next_action_and_cannot_repeat(self):
        policy = WorkflowPolicy.from_mapping(self.document())
        completed = set()
        for capability in INPUT_DEPENDENCIES:
            policy.authorize(capability, completed)
            completed.add(capability)
            with self.assertRaises(WorkflowPolicyError):
                policy.authorize(capability, completed)
        self.assertTrue(policy.complete(completed))

    def test_rejects_cycles(self):
        document = self.document()
        document["workflow"]["steps"][0]["depends_on"] = ["invoice_persistence"]
        with self.assertRaisesRegex(WorkflowPolicyError, "cycle"):
            WorkflowPolicy.from_mapping(document)

    def test_rejects_missing_required_capability(self):
        document = self.document()
        document["workflow"]["steps"].pop()
        with self.assertRaises(WorkflowPolicyError):
            WorkflowPolicy.from_mapping(document)


if __name__ == "__main__":
    unittest.main()