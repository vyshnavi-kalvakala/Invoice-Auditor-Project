"""Validated workflow policy, independent of LLM decisions and transport."""

from dataclasses import dataclass
from pathlib import Path


class WorkflowPolicyError(ValueError):
    pass


class WorkflowPaused(RuntimeError):
    """A specialist needs input or authorization; the workflow resumes from its checkpoint."""


INPUT_DEPENDENCIES = {
    "invoice_extraction": set(),
    "invoice_translation": {"invoice_extraction"},
    "invoice_structuring": {"invoice_translation"},
    "business_validation": {"invoice_structuring"},
    "audit_reporting": {
        "invoice_extraction", "invoice_translation", "invoice_structuring",
        "business_validation",
    },
    "invoice_persistence": {"audit_reporting", "business_validation"},
}


@dataclass(frozen=True)
class WorkflowStep:
    capability: str
    required: bool
    depends_on: tuple[str, ...]


@dataclass(frozen=True)
class WorkflowPolicy:
    name: str
    version: str
    max_decisions: int
    steps: tuple[WorkflowStep, ...]
    deadline_seconds: int = 3600
    max_attempts: int = 2

    @classmethod
    def from_mapping(cls, document):
        workflow = document["workflow"]
        steps = tuple(
            WorkflowStep(
                capability=step["capability"],
                required=step.get("required", True),
                depends_on=tuple(step.get("depends_on", [])),
            )
            for step in workflow["steps"]
        )
        names = {step.capability for step in steps}
        if len(names) != len(steps) or names != set(INPUT_DEPENDENCIES):
            raise WorkflowPolicyError("Workflow must define each supported capability exactly once")
        for step in steps:
            if step.required is not True:
                raise WorkflowPolicyError("Financial workflow capabilities must be required")
            if not set(step.depends_on) <= names:
                raise WorkflowPolicyError("Workflow contains an unknown dependency")
        policy = cls(
            name=str(workflow["name"]),
            version=str(workflow["version"]),
            max_decisions=int(workflow.get("max_decisions", 20)),
            steps=steps,
            deadline_seconds=int(workflow.get("deadline_seconds", 3600)),
            max_attempts=int(workflow.get("max_attempts", 2)),
        )
        if not 1 <= policy.max_attempts <= 5 or not 1 <= policy.deadline_seconds <= 86400:
            raise WorkflowPolicyError("max_attempts or deadline_seconds is out of range")
        if not len(steps) <= policy.max_decisions <= 100:
            raise WorkflowPolicyError("max_decisions must be between the step count and 100")
        completed = set()
        while len(completed) < len(steps):
            eligible = policy.eligible(completed)
            if not eligible:
                raise WorkflowPolicyError("Workflow dependencies contain a cycle")
            completed.update(eligible)
        return policy

    @classmethod
    def load(cls, path=None):
        import yaml

        config_path = Path(path) if path else Path(__file__).parents[1] / "configs" / "workflow.yaml"
        with config_path.open(encoding="utf-8") as source:
            return cls.from_mapping(yaml.safe_load(source))

    def eligible(self, completed):
        return [
            step.capability for step in self.steps
            if step.capability not in completed
            and (set(step.depends_on) | INPUT_DEPENDENCIES[step.capability]) <= set(completed)
        ]

    def authorize(self, capability, completed):
        if capability not in self.eligible(completed):
            raise WorkflowPolicyError(f"Capability is not eligible: {capability}")

    def complete(self, completed):
        return all(not step.required or step.capability in completed for step in self.steps)