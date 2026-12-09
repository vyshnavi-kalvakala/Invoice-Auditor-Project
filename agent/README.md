# Agent Service

The core service. Watches a folder for invoices, extracts and translates them,
validates against the ERP, writes an audit trail, indexes for retrieval, and
serves the query + human-review API.

Container `invoice-agent` · internal port `8000` · host port `8000`

## Dependencies

postgres (audit trail, checkpoints), qdrant (vectors), redis (cache), mock-erp
(ERP lookups over HTTP), AWS Bedrock (translation, generation, embeddings).
Compose waits for all four containers to be healthy before starting.

## Environment

| Variable | Req | Example | Purpose |
|---|---|---|---|
| `DATABASE_URL` | ✅ | `postgresql+psycopg://user:pass@postgres:5432/invoice_auditor` | Audit trail + LangGraph checkpoints |
| `REDIS_URL` | ✅ | `redis://redis:6379/0` | Translation + query cache |
| `QDRANT_URL` | ✅ | `http://qdrant:6333` | Vector store |
| `MOCK_ERP_URL` | ✅ | `http://mock-erp:8000` | ERP API base URL |
| `INCOMING_DIR` | ✅ | `/app/data/incoming` | Watched folder |
| `PROCESSED_DIR` | | `/app/data/processed` | Completed and duplicate pairs |
| `REPORT_OUTPUT_DIR` | | `/app/data/reports` | Durable report files |
| `MCP_<AGENT>_URL` | | `http://agent:8000/mcp/<agent>/` | Per-agent MCP tool endpoint (EXTRACTOR, TRANSLATOR, STRUCTURER, VALIDATOR, REPORTER) |
| `MCP_ALLOWED_INVOICE_DIR` | | `/app/data/incoming` | Filesystem boundary for extraction tools |
| `MCP_ALLOWED_HOSTS` | | `localhost,localhost:*,127.0.0.1,127.0.0.1:*,agent,agent:*` | Hosts accepted by MCP transport security |
| `A2A_ADVERTISED_HOST` | | `agent` | Host published in the Extractor Agent card |
| `A2A_ADVERTISED_PORT` | | `8000` | Port published in the Extractor Agent card |
| `A2A_ADVERTISED_PROTOCOL` | | `http` | Protocol published in the Extractor Agent card |
| `A2A_EXTRACTOR_URL` | | `http://agent:8000/a2a/extractor` | Extractor endpoint used by the Main Orchestrator |
| `A2A_TRANSLATOR_URL` | | `http://agent:8000/a2a/translator` | Translator endpoint used by the Main Orchestrator |
| `A2A_STRUCTURER_URL` | | `http://agent:8000/a2a/structurer` | Structuring endpoint used by the Main Orchestrator |
| `A2A_VALIDATOR_URL` | | `http://agent:8000/a2a/validator` | Business-validation endpoint used by the Main Orchestrator |
| `A2A_REPORTER_URL` | | `http://agent:8000/a2a/reporter` | JSON/HTML reporting endpoint used by the Main Orchestrator |
| `A2A_ORCHESTRATOR_URL` | | `http://agent:8000/a2a/orchestrator` | Main ADK Orchestrator endpoint used by the folder monitor |
| `A2A_HUMAN_AUDIT_URL` | | `http://127.0.0.1:8000/a2a/human-audit` | Human Audit endpoint used by the review API |
| `A2A_HUMAN_AUDIT_TIMEOUT_SECONDS` | | `600` | Timeout for the complete human-review workflow |
| `ADK_AGENT_MODEL` | | `bedrock/us.anthropic.claude-haiku-4-5-20251001-v1:0` | LiteLLM model used by every prompted ADK agent |
| `A2A_TIMEOUT_SECONDS` | | `60` | Per-attempt Extractor A2A timeout |
| `A2A_MAX_ATTEMPTS` | | `3` | Extractor A2A transport attempts |
| `A2A_RETRY_SECONDS` | | `1` | Delay between Extractor A2A attempts |
| `AWS_ACCESS_KEY_ID` | ✅ | — | Bedrock |
| `AWS_SECRET_ACCESS_KEY` | ✅ | — | Bedrock |
| `AWS_DEFAULT_REGION` | | `us-east-1` | Bedrock region |
| `MONITOR_MAX_WORKERS` | ✅ | `4` | Concurrent invoice workers |
| `PAIR_TIMEOUT_SECONDS` | ✅ | `180` | How long to wait for a `.meta.json` sidecar |
| `TESSERACT_LANGUAGES` | | `eng+deu+spa` | OCR language packs |
| `STARTUP_MAX_ATTEMPTS` | | `10` | Bounded dependency checks |
| `STARTUP_RETRY_SECONDS` | | `2` | Delay between dependency checks |

`MOCK_ERP_URL` uses the **internal** port 8000, not the 8001 host mapping.

## Run

With Compose (recommended, from the repo root):

```bash
docker compose up --build agent
```

Standalone, against an already-running stack:

```bash
cd agent
docker build -t invoice-agent:1.0 .

docker run --rm --name invoice-agent \
  --network aug26-sp1-l1-fa3-proj-group-30_invoice_network \
  -p 8000:8000 \
  -v "$(pwd)/../data:/app/data" \
  --env-file ../.env \
  invoice-agent:1.0
```

The network name is derived from the repo directory name — check with
`docker network ls` if you cloned into a differently-named folder.

Locally without Docker you also need Tesseract (`eng`, `deu`, `spa`) and
Poppler installed on the host:

```bash
cd agent
python3.11 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

## Observability

Set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and optionally `LANGFUSE_HOST`
to enable tracing. The service uses Langfuse Python SDK v4.7 or later in the v4
series and OpenTelemetry ingestion. LiteLLM generations have their own spans;
raw-request duplicate spans are suppressed to avoid empty rows and updates to
already-ended parent spans.

`rag-query`, RAG MCP steps, embeddings, and human-review steps explicitly record
input/output using the existing PII redaction policy. Embedding output contains
vector counts and dimensions, not full vectors. Cached queries still record the
final response, but do not execute retrieval or generation steps.

With pytest installed, run `pytest test_rag_observability.py` from the agent
directory. Set `RUN_LANGFUSE_SMOKE_TEST=true` to also send synthetic data and
verify stored payloads through `GET /api/public/v2/observations`. This test
requires Langfuse credentials and accounts for asynchronous indexing. Historical
empty traces are not backfilled.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health/live` | Process liveness |
| GET | `/health/ready` | Dependency and monitor readiness |
| MCP | `/mcp/` | Streamable HTTP endpoint; exposes `data_harvester` |
| A2A | `/a2a/orchestrator` | Prompted Google ADK Main Orchestrator Agent |
| A2A | `/a2a/extractor` | Standard A2A endpoint for the Google ADK Extractor Agent |
| A2A | `/a2a/translator` | Standard A2A endpoint for the Google ADK Translator Agent |
| A2A | `/a2a/structurer` | Standard A2A endpoint for the Google ADK Structuring Agent |
| A2A | `/a2a/validator` | Standard A2A endpoint for the Google ADK Business Validation Agent |
| A2A | `/a2a/reporter` | Standard A2A endpoint for the Google ADK Reporting Agent |
| A2A | `/a2a/human-audit` | Google ADK Human Audit coordinator |
| POST | `/rag/rebuild` | Rebuild Qdrant from PostgreSQL |
| GET | `/list_invoices` | All processed invoices with status |
| GET | `/invoice_ids` | IDs for the UI filter dropdown |
| GET | `/invoice_details/{invoice_id}` | Header, line items, discrepancies |
| GET | `/discrepancy_invoice_ids` | Invoices needing review |
| POST | `/agent_query` | `{"query": "...", "invoice_id": "..."}` — natural-language question |
| POST | `/human_review/{invoice_id}` | Submit corrections, re-validate, reindex |

## How it works

**Ingestion** — triggered by the folder watcher and coordinated by the persona-driven
Main Orchestrator. The default policy retains these financial dependencies:

```
monitor → Main Orchestrator Agent (A2A) → Extractor Agent (A2A) → data_harvester (MCP)
        → Translator Agent (A2A) → Structuring Agent (A2A)
        → Business Validation Agent (A2A) → Reporting Agent (A2A)
        → database → index
```

### Capability-Based Orchestration

The orchestrator no longer exposes a `run_invoice_pipeline` tool. Its persona
uses `start_invoice_workflow`, `discover_agents`, `execute_capability`, and
`get_workflow_status`. It reads approved Agent Card descriptions and skills,
selects an eligible specialist, and invokes it through the existing typed A2A
clients. Invoice facts are passed between agents by server-side artifact bindings,
not copied or generated by the coordinator LLM. RAG queries retain their existing
dedicated delegation tool.

The policy lives in `app/configs/workflow.yaml`. `INVOICE_WORKFLOW_PATH` can point
to another YAML file inside the container. Every invoice capability remains
mandatory. Additional dependencies are configurable, but code-enforced input
dependencies cannot be removed by editing YAML. Cycles, missing capabilities,
repeated steps, and premature persistence are rejected. Adding a new business
capability requires a typed executor adapter and tests, not just an Agent Card.

Discovery starts from operator-approved URLs, not URLs supplied by invoices or
the LLM. By default it uses the five existing `A2A_*_URL` specialist settings and
fetches `<endpoint>/.well-known/agent-card.json`. Defaults agree with
`A2A_ADVERTISED_HOST`, `A2A_ADVERTISED_PORT`, and `A2A_ADVERTISED_PROTOCOL`.
The registry caches verified cards for five minutes. It supports legacy `url`
cards and newer `supportedInterfaces` cards with JSON-RPC bindings. Cards must
advertise the exact trusted endpoint; redirects are not followed. Unavailable
or invalid cards are excluded, and absence of an approved candidate stops work.

For multiple specialists per capability, set `A2A_AGENT_REGISTRY_JSON` to a JSON
array of bindings. This replaces the default registry, so include all five
remote capabilities. For example:

```json
[
  {"agent_id":"extractor","capability":"invoice_extraction","endpoint":"http://agent:8000/a2a/extractor","card_url":"http://agent:8000/a2a/extractor/.well-known/agent-card.json"},
  {"agent_id":"translator","capability":"invoice_translation","endpoint":"http://agent:8000/a2a/translator","card_url":"http://agent:8000/a2a/translator/.well-known/agent-card.json"},
  {"agent_id":"structurer","capability":"invoice_structuring","endpoint":"http://agent:8000/a2a/structurer","card_url":"http://agent:8000/a2a/structurer/.well-known/agent-card.json"},
  {"agent_id":"validator","capability":"business_validation","endpoint":"http://agent:8000/a2a/validator","card_url":"http://agent:8000/a2a/validator/.well-known/agent-card.json"},
  {"agent_id":"reporter","capability":"audit_reporting","endpoint":"http://agent:8000/a2a/reporter","card_url":"http://agent:8000/a2a/reporter/.well-known/agent-card.json"}
]
```

Add another binding with a unique `agent_id` and the same capability to offer an
alternative. These are operator-approved contract-compatible assignments; a card's
free-text skill description does not grant authorization. Restart the service
after changing registry configuration. Rebuild the image, or mount a configuration
file and set `INVOICE_WORKFLOW_PATH`, after changing workflow policy.

Discovery and invocation use `INTERNAL_API_TOKEN`; nested Agent Card routes are
authenticated. Remote agents must accept that token and the current JSON-RPC
request/response contracts. Use HTTPS outside the trusted Compose network.

Manual-review recommendations or discrepancies are saved as pending review;
reporting and persistence do not constitute human approval. Corrections still
use the existing Human Audit API. Specialist failures stop execution. Dynamic
specialist calls and the outer orchestrator request each use one transport
attempt to avoid automatic repetition of side effects. Inspect saved records
before manually resubmitting a timed-out invoice.

Execution and tool-call limits constrain the coordination loop. Premature model
completion is rejected, and successful ingestion requires a policy-verified
terminal result. With the default linear dependencies there is one eligible
capability at each stage; agent selection is dynamic, not unrestricted ordering.

Current deployment limits: in-flight coordination state uses ADK invocation
state, not durable restart checkpoints. The existing full-result handoff is
process-local, so keep the orchestrator and folder monitor in the same service
process. This change does not add cross-process completion storage, long-running
A2A task polling, automatic failover, or automatic human approval. Nonterminal
specialist responses stop the current execution rather than starting duplicate work.

Focused orchestration tests, without Bedrock or database services:

```bash
INTERNAL_API_TOKEN=test-token-0123456789abcdef python -m unittest \
  test_workflow_policy test_agent_registry test_persona_orchestrator \
  test_main_orchestrator test_new_specialist_adk
```

Each invoice needs **two files** sharing a stem: the document (`.pdf`, `.docx`,
`.png`) and a `.meta.json` sidecar. The watcher waits `PAIR_TIMEOUT_SECONDS` for
the pair. Files are deduplicated by **checksum**, not filename, so a renamed
re-upload is skipped. Successful pairs and checksum duplicates move to
`PROCESSED_DIR`; failed pairs remain in the incoming directory.

**Query** (`app/rag_graph/`):

```
classify ─┬─ structured → SQL ──────────────┐
          └─ open-ended → retrieve ─────────┴─▶ generate → evaluate (RAG Triad)
                                                              │
                                              pass ≥0.7 ──────┴────── retry (max 3)
```

Structured questions ("List all the vendors") answer from SQL in seconds.
Open-ended ones run retrieval plus RAGAS evaluation and take significantly
longer. Passing answers are cached in Redis.

**Human review** keeps the existing `POST /human_review/{invoice_id}` request
format and delegates to the Human Audit agent:

```text
review API -> Human Audit (A2A) -> load invoice -> save proposed feedback
  -> revalidate=false: return without applying corrections
  -> revalidate=true: apply corrections -> Business Validation (A2A)
     -> Reporting (A2A) -> update existing invoice -> refresh Qdrant
```

Numeric/date conversion and structured-invoice validation happen only after the
`revalidate` conditional. Existing feedback-storage checks for supported fields
and line-item ownership remain in place. The graph retains PostgreSQL
checkpointing. Database line-item IDs stay local to review persistence rather
than being sent as unsupported specialist-contract fields.

A completed validation can have a failed business verdict; it is still reported
and saved. Specialist transport failures stop before review persistence.
Human Audit uses the existing transactional review updater, not ingestion's
checksum-based insert/skip operation. Reporting only creates artifacts; it does
not own database updates. Review reports use a revision suffix, leaving the
previous report files intact.

Responses include `feedback_recorded`, `review_persisted`, `validation_status`,
`recommendation`, report paths, and `index_status`. A failed index refresh returns
the saved review with `index_status="failed"`, rather than implying the database
transaction rolled back. Use `POST /rag/rebuild` to rebuild the index from the
saved database records.

Review submissions use one A2A transport attempt: feedback writes do not yet
have durable request deduplication. After a timeout or failed workflow, check
the saved feedback before resubmitting. Revision-specific reports do not make
the database workflow idempotent.

Focused tests (from `agent/`, with project dependencies installed):

```bash
python -m unittest test_human_audit_a2a test_new_specialist_adk test_main_orchestrator test_contracts
```

## Layout

```
agent/
├── main.py                 FastAPI app and endpoints
├── Dockerfile              Two-stage build; OCR binaries in the runtime stage
└── app/
    ├── configs/rules.yaml  Validation tolerances (price 5%, tax 2%, qty 0%)
    ├── connections/        Postgres, Qdrant, Redis, checkpointer
    ├── database/models.py  SQLAlchemy models
    ├── ingestion/          Folder watcher, checksum dedupe, file helpers
    ├── *_agent/            ADK agents, each with its own mcp_tool_server
    ├── reporting_agent/persistence.py  PostgreSQL write and Qdrant indexing
    ├── rag_graph/          Query pipeline nodes
    ├── humanaudit/         Corrections, re-validation, reindex
    ├── rag/                Embeddings, Qdrant setup, eval config
    └── services/           Redis query cache
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| Container won't start | A dependency is unhealthy — `docker compose ps`. |
| Invoice never processes | Sidecar missing, malformed, or late past the timeout. |
| `Skipping previously processed invoice` | Checksum already recorded — intended. |
| OCR returns nothing | Missing Tesseract language pack for that document. |
| Bedrock `AccessDenied` | Bad credentials or model not enabled in your region. |
| Qdrant version warning | Minor client/server mismatch. Harmless. |
| Queries always slow | Open-ended path; failed RAGAS evaluation triggers up to 3 retries. |

## Security

Runs as non-root `appuser`. Two-stage build keeps compilers out of the runtime
image. All credentials come from the environment, never from code.

> ⚠️ `.dockerignore` patterns like `.env` match **only the build-context root**,
> so `agent/app/.env` is *not* excluded and currently ships inside the image at
> `/app/app/.env`. Delete it or add `**/.env` to `agent/.dockerignore`, then
> rebuild. Verify with `docker history aug26-sp1-l1-fa3-proj-group-30-agent`.
