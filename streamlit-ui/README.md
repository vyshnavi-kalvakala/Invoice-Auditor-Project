# Streamlit UI

The auditor dashboard. Review processed invoices, inspect discrepancies, correct
extracted values, and ask natural-language questions about the invoice corpus.

Container `invoice-streamlit` · internal port `8501` · host port `8501`

Holds **no database or AWS credentials** — every call goes through the agent's
HTTP API via [`service.py`](./service.py).

## Environment

| Variable | Req | Default | Purpose |
|---|---|---|---|
| `AGENT_API_URL` | | `http://agent:8000` | Agent API base URL |

That's the only one. The in-code fallback is `http://localhost:8000`, which is
what you want when running the UI on your host.

Depends on the agent being healthy; Compose enforces this.

## Run

With Compose (from the repo root):

```bash
docker compose up --build streamlit-ui
```

Standalone, against a running agent:

```bash
cd streamlit-ui
docker build -t invoice-streamlit:1.0 .

docker run --rm --name invoice-streamlit \
  --network aug26-sp1-l1-fa3-proj-group-30_invoice_network \
  -p 8501:8501 \
  -e AGENT_API_URL="http://agent:8000" \
  invoice-streamlit:1.0
```

Locally without Docker (no system packages needed — fastest way to iterate, since
edits hot-reload):

```bash
cd streamlit-ui
python3.11 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
export AGENT_API_URL="http://localhost:8000"
streamlit run app.py
```

Opens <http://localhost:8501>.

## Pages

| Page | File | Purpose |
|---|---|---|
| Home | `app.py` | Dashboard overview |
| Invoices | `pages/1_Invoices.py` | All invoices with status and recommendation |
| Invoice Details | `pages/2_Invoice_Details.py` | Summary, header, line items, discrepancies |
| Human Review | `pages/3_Human_Review.py` | Correct values and re-validate |
| Query | `pages/5_Query.py` | Ask questions; shows answer, RAG metrics, cache status |

Streamlit builds the sidebar from the numeric filename prefixes. Slot `4` is free.

## Query page

Type a question or click a sample to fill the box. Optionally restrict to one
invoice with the dropdown — questions phrased about "this invoice" need one
selected, otherwise the agent asks for an ID.

| Path | Example | Typical time |
|---|---|---|
| Structured (SQL) | "List all the vendors" | 2–4s, instant when cached |
| Open-ended (retrieval + RAG Triad) | "Explain this invoice" | 30s+ |

A **⚡ Cache Hit** badge appears when the answer came from Redis.

## API calls

All HTTP lives in [`service.py`](./service.py):

| Function | Endpoint |
|---|---|
| `list_invoices()` | `GET /list_invoices` |
| `fetch_invoice_ids()` | `GET /invoice_ids` |
| `fetch_discrepancy_invoice_ids()` | `GET /discrepancy_invoice_ids` |
| `get_invoice_details(id)` | `GET /invoice_details/{id}` |
| `agent_query(query, invoice_id)` | `POST /agent_query` |
| `submit_corrections(id, payload)` | `POST /human_review/{id}` |

30s timeout (120s for corrections); invoice-ID lookups cached 60s.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `API request failed:` with no detail | The agent errored — check `docker compose logs agent`. |
| Empty invoice dropdown | No invoices processed, or agent unreachable. |
| UI won't start | Agent isn't healthy yet; Compose waits for it. |
| Connection refused locally | `AGENT_API_URL` points at `agent`, which only resolves inside Docker. Use `localhost`. |
| Query spins 30s+ | Expected for open-ended questions. |

## Known issues

- `app.py` home-page metrics are hardcoded placeholders (120/85/10/25). Wire them
  to `GET /list_invoices`.
- `api_request()` raises `Exception("API request failed: ")` without the status
  code or response body, so backend errors render blank. Include `str(e)` and
  `response.text`.

## Security

Non-root `appuser`, no credentials beyond `AGENT_API_URL`, started with
`--server.headless=true`. `.dockerignore` excludes `.env`, `__pycache__`, `*.pyc`.
