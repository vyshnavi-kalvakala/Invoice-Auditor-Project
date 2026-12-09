import os

from app.orchestrator_agent.specialist_client import send_specialist_request
from app.structuring_agent.service import StructuringAgentResponse


class StructuringA2AClient:
    def __init__(self, endpoint=None, timeout=None, attempts=None, retry_delay=None):
        self.endpoint = endpoint or os.getenv("A2A_STRUCTURER_URL", "http://127.0.0.1:8000/a2a/structurer")
        self.timeout = timeout or float(os.getenv("A2A_TIMEOUT_SECONDS", "60"))
        self.attempts = attempts or int(os.getenv("A2A_MAX_ATTEMPTS", "3"))
        self.retry_delay = retry_delay if retry_delay is not None else float(os.getenv("A2A_RETRY_SECONDS", "1"))

    def structure(self, request):
        return send_specialist_request(
            request,
            endpoint=self.endpoint,
            response_type=StructuringAgentResponse,
            agent_name="Structuring Agent",
            timeout=self.timeout,
            attempts=self.attempts,
            retry_delay=self.retry_delay,
        )
