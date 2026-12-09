import os

from app.business_validation_agent.service import BusinessValidationAgentResponse
from app.orchestrator_agent.specialist_client import send_specialist_request


class BusinessValidationA2AClient:
    def __init__(self, endpoint=None, timeout=None, attempts=None, retry_delay=None):
        self.endpoint = endpoint or os.getenv("A2A_VALIDATOR_URL", "http://127.0.0.1:8000/a2a/validator")
        self.timeout = timeout or float(os.getenv("A2A_TIMEOUT_SECONDS", "60"))
        self.attempts = attempts or int(os.getenv("A2A_MAX_ATTEMPTS", "3"))
        self.retry_delay = retry_delay if retry_delay is not None else float(os.getenv("A2A_RETRY_SECONDS", "1"))

    def validate(self, request):
        return send_specialist_request(
            request,
            endpoint=self.endpoint,
            response_type=BusinessValidationAgentResponse,
            agent_name="Business Validation Agent",
            timeout=self.timeout,
            attempts=self.attempts,
            retry_delay=self.retry_delay,
        )
