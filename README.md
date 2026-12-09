# AI Invoice Auditor

Ingests multilingual invoices from a watched folder, validates them against ERP
master data, flags discrepancies, and answers natural-language questions over the
results. Six containers, one command.

## Architecture

```
streamlit-ui (8501) ──HTTP──▶ agent (8000) ──┬──▶ mock-erp (8000) ──▶ postgres (5432)
                                ▲         ├──▶ qdrant (6333)
                          data/incoming   └──▶ redis (6379)
```

| Service | Build / image | Host port | Role |
|---|---|---|---|
| `agent` | `./agent` | 8000 | Ingestion, validation, RAG, human review |
| `mock-erp` | `./mock-erp` | 8001 | ERP master data over HTTP |
| `streamlit-ui` | `./streamlit-ui` | 8501 | Auditor dashboard |
| `postgres` | `postgres:16` | 5432 | Audit trail, ERP tables, checkpoints |
| `qdrant` | `qdrant/qdrant:v1.15.3` | 6333 | Vector index |
| `redis` | `redis:7` | 6379 | Translation + query cache |

The agent never queries the `erp` schema directly — all ERP data goes through the
mock-erp HTTP API.

## Prerequisites

Docker Engine with Compose v2, AWS credentials with Bedrock access, and free
ports 8000/8001/8501/5432/6333/6379.

## Run

```bash
cp .env.example .env     # fill in the values below
docker compose up --build
```

Then open <http://localhost:8501> (dashboard), <http://localhost:8000/docs>
(agent API), <http://localhost:8001/docs> (ERP API).

## Environment

Single `.env` at the repo root. Variables marked ✅ are mandatory — Compose
refuses to start without them.

| Variable | Req | Example | Used by |
|---|---|---|---|
| `POSTGRES_DB` | | `invoice_auditor` | postgres |
| `POSTGRES_USER` | ✅ | `invoice_user` | postgres |
| `POSTGRES_PASSWORD` | ✅ | — | postgres |
| `DATABASE_URL` | ✅ | `postgresql+psycopg://invoice_user:pass@postgres:5432/invoice_auditor` | agent, mock-erp |
| `REDIS_URL` | ✅ | `redis://redis:6379/0` | agent |
| `QDRANT_URL` | ✅ | `http://qdrant:6333` | agent |
| `MOCK_ERP_URL` | ✅ | `http://mock-erp:8000` | agent |
| `INCOMING_DIR` | ✅ | `/app/data/incoming` | agent |
| `PROCESSED_DIR` | | `/app/data/processed` | agent |
| `REPORT_OUTPUT_DIR` | | `/app/data/reports` | agent |
| `AWS_ACCESS_KEY_ID` | ✅ | — | agent |
| `AWS_SECRET_ACCESS_KEY` | ✅ | — | agent |
| `AWS_DEFAULT_REGION` | | `us-east-1` | agent |
| `MONITOR_MAX_WORKERS` | ✅ | `4` | agent |
| `PAIR_TIMEOUT_SECONDS` | ✅ | `180` | agent |
| `TESSERACT_LANGUAGES` | | `eng+deu+spa` | agent |
| `STARTUP_MAX_ATTEMPTS` | | `10` | agent |
| `STARTUP_RETRY_SECONDS` | | `2` | agent |
| `AGENT_API_URL` | | `http://agent:8000` | streamlit-ui |

Use **Compose service names** (`postgres`, `qdrant`, `redis`, `mock-erp`,
`agent`), not `localhost`, and the **internal** port in `MOCK_ERP_URL`
(8000, not the 8001 host mapping).

## Processing an invoice

Drop the document **and** its `.meta.json` sidecar into `data/incoming/`:

```bash
cp INV_EN_007.pdf INV_EN_007.meta.json data/incoming/
docker compose logs -f agent
```

Pipeline: `extract → translate → validate → report → index`. Accepts `.pdf`,
`.docx`, `.png`; PDFs fall back to OCR (en/de/es). Files are deduplicated by
checksum. Successfully processed pairs and checksum duplicates are moved from
`data/incoming/` to `data/processed/`; failures remain in the inbox for retry.

## Structure

```
├── docker-compose.yaml
├── agent/           FastAPI + LangGraph workflows   → agent/README.md
├── mock-erp/        ERP stand-in                     → mock-erp/README.md
├── streamlit-ui/    Auditor dashboard                → streamlit-ui/README.md
├── database/init.sql  Creates erp, audit, langgraph schemas
└── data/incoming/   Watched folder (bind-mounted into agent)
```

## Persistence

| Store | Volume | Survives `down` | Survives `down -v` |
|---|---|---|---|
| postgres | `postgres_data` | ✅ | ❌ |
| qdrant | `qdrant_data` | ✅ | ❌ |
| redis | none | ❌ | ❌ |
| `data/` | bind mount | ✅ | ✅ |

Redis has no volume **by design** — it holds only regenerable cache entries and
runs with `--save "" --appendonly no`. PostgreSQL is the system of record.

## Common commands

```bash
docker compose up -d --build agent     # rebuild one service
docker compose logs -f agent           # follow logs
docker exec -it invoice-agent bash     # shell in

curl -X POST http://localhost:8000/rag/rebuild  # rebuild Qdrant from PostgreSQL

docker exec -it invoice-postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  -c "select invoice_number, vendor_name, validation_status from audit.invoice_audit;"

docker compose down      # keeps data
docker compose down -v   # deletes all data
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| `VAR must be set` | Missing variable in `.env`. |
| Port already allocated | Free the port or remap it. |
| Agent restarts repeatedly | A dependency is unhealthy — check `docker compose ps`. |
| Invoice never processes | Sidecar missing, malformed, or late past `PAIR_TIMEOUT_SECONDS`. |
| Invoice skipped | Checksum already in the audit trail — intended. |
| Bedrock auth errors | Bad credentials or model not enabled in your region. |
| Data gone after restart | You ran `down -v`. |

## Known issues

1. `agent/app/.env` is **baked into the agent image** — `.dockerignore` patterns
   match only the context root. Delete it or add `**/.env`, then rebuild.
2. Compose sets `AWS_DEFAULT_REGION` but several modules read `AWS_REGION`
   (unset → falls back to `us-east-1`). Set both.
3. `classify_query.py` uses `temperature=0.7`, so the same question can route to
   different intents across runs. Should be `0`.
4. `streamlit-ui/service.py` discards error detail, so backend failures surface
   in the UI as a blank message.
5. Streamlit home-page metrics are hardcoded placeholders.
6. `POST /human_review/{id}` builds its `thread_id` from the invoice id alone, so
   repeated reviews accumulate state. `/agent_query` already appends a UUID.
