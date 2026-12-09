import os
import requests

AGENT_API_URL=os.getenv("AGENT_API_URL", "http://agent:8000")

if not AGENT_API_URL:
    raise ValueError("Please provide api url in the .env file")



class ApiError(Exception):
    """Raised when the agent API returns an error or cannot be reached."""

    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


def api_request(method, endpoint, timeout=30, **kwargs):
    url=f"{AGENT_API_URL.rstrip('/')}/{endpoint.lstrip('/')}"

    try:
        response=requests.request(method,url,timeout=timeout,**kwargs)

        response.raise_for_status()
        return response.json()

    except requests.HTTPError as exc:
        status_code=exc.response.status_code
        try:
            detail=exc.response.json().get("detail",exc.response.text)
        except ValueError:
            detail=exc.response.text
        raise ApiError(
            f"API request failed ({status_code}): {detail}",
            status_code=status_code,
        ) from exc

    except requests.RequestException as exc:
        raise ApiError(f"API request failed: {exc}") from exc

def list_invoices():
    """Return every processed invoice, or an empty list when none exist.

    The agent replies 404 when the audit table is empty, which is an expected
    state rather than a failure, so it is normalised to an empty list here.
    """
    try:
        return api_request("GET","/list_invoices")
    except ApiError as exc:
        if exc.status_code == 404:
            return []
        raise


def fetch_invoice_ids():
    """Return every known invoice ID, or an empty list when none exist."""
    try:
        data = api_request("GET",f"/invoice_ids")
    except ApiError as exc:
        if exc.status_code == 404:
            return []
        raise

    if isinstance(data,dict):
        invoice_ids = data.get("invoice_ids",[])
    elif isinstance(data,list):
        invoice_ids = data
    else:
        raise ValueError("Unexpected response from invoice IDs")

    return [str(invoice_id) for invoice_id in invoice_ids if invoice_id is not None]


def fetch_dashboard_summary():
    """Return invoice counts for the dashboard overview, defaulting to zeros."""
    try:
        return api_request("GET","/dashboard_summary")
    except ApiError as exc:
        if exc.status_code == 404:
            return {
                "total_invoices": 0,
                "passed_invoices": 0,
                "failed_invoices": 0,
                "manual_review_invoices": 0,
            }
        raise


def fetch_discrepancy_invoice_ids():
    """Return invoice IDs with discrepancies, or an empty list when none exist."""
    try:
        data =  api_request("GET",f"/discrepancy_invoice_ids")
    except ApiError as exc:
        if exc.status_code == 404:
            return []
        raise

    if isinstance(data,dict):
        invoice_ids = data.get("discrepancy_ids",[])
    elif isinstance(data,list):
        invoice_ids = data
    else:
        raise ValueError("Unexpected response from discrepancy invoice IDs")

    return [str(invoice_id) for invoice_id in invoice_ids if invoice_id is not None]


def agent_query(query,invoice_id=None):
    payload={"query":query}
    if invoice_id:
        payload["invoice_id"]=invoice_id

    print(f"Payload{payload}")

    # RAG answering plus evaluation takes longer than ordinary reads.
    return api_request("POST","/agent_query",timeout=180,json=payload)


def get_invoice_details(invoice_id):
    return api_request("GET",f"/invoice_details/{invoice_id}")

def submit_corrections(invoice_id,payload):
    """Expected endpoint: POST/human-review/{invoice_id}
    Adapt this URL to match your actual FASTAPI endpoint.
    """

    response=requests.post(f"{AGENT_API_URL}/human_review/{invoice_id}",
                           json=payload,
                           timeout=120)

    response.raise_for_status()
    return response.json()
