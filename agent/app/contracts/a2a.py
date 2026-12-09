from typing import Generic, Literal, TypeVar
from uuid import uuid4

from pydantic import Field, model_validator

from app.contracts.base import ContractModel
from app.contracts.errors import AgentError


PayloadT = TypeVar("PayloadT")
ResultT = TypeVar("ResultT")

AgentTaskStatus = Literal[
    "submitted",
    "working",
    "completed",
    "failed",
    "input_required",
    "auth_required",
    "cancelled",
]


def generate_id() -> str:
    return str(uuid4())


class AgentRequest(ContractModel, Generic[PayloadT]):
    task_id: str = Field(default_factory=generate_id, min_length=1, max_length=128)
    correlation_id: str = Field(default_factory=generate_id, min_length=1, max_length=128)
    thread_id: str = Field(min_length=1, max_length=128)
    invoice_id: str | None = Field(default=None, max_length=128)
    requesting_agent: str = Field(min_length=1, max_length=128)
    payload: PayloadT


class AgentResponse(ContractModel, Generic[ResultT]):
    task_id: str = Field(min_length=1, max_length=128)
    correlation_id: str = Field(min_length=1, max_length=128)
    status: AgentTaskStatus
    result: ResultT | None = None
    errors: list[AgentError] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    trace_id: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def validate_terminal_payload(self):
        if self.status == "completed" and self.result is None:
            raise ValueError("A completed agent response requires a result")
        if self.status == "failed" and not self.errors:
            raise ValueError("A failed agent response requires at least one error")
        return self
