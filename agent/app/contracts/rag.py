from pydantic import Field

from app.contracts.a2a import AgentRequest, AgentResponse
from app.contracts.base import ContractModel


class RagQueryRequest(ContractModel):
    query: str = Field(min_length=1, max_length=4000)
    invoice_id: str | None = Field(default=None, max_length=128)


class RagQueryResult(ContractModel):
    answer: str = Field(min_length=1)
    rag_metrics: dict[str, float] | None = None
    rag_average_score: float | None = None
    evaluation_passed: bool = False
    cache_hit: bool = False
    manual_review_required: bool = False
    redactions: list[str] = Field(default_factory=list)
    guardrail_flags: list[str] = Field(default_factory=list)


RagAgentRequest = AgentRequest[RagQueryRequest]
RagAgentResponse = AgentResponse[RagQueryResult]
