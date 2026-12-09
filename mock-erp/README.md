# Mock ERP Service

Stands in for a real ERP system. Serves vendor, SKU and purchase-order master
data over HTTP so the agent can validate invoices against it.

Container `invoice-mock-erp` · internal port `8000` · host port `8001`

## Why it's a separate service

The agent shares a database server with this service but must **never** query the
`erp` schema directly — every lookup goes through this HTTP API. That keeps the
boundary real, so the mock could be swapped for an actual ERP without touching
agent code.

| Schema | Owner | Tables |
|---|---|---|
| `erp` | mock-erp | `vendors`, `sku_master`, `purchase_orders`, `po_line_items` |
| `audit` | agent | `invoice_audit`, `invoice_line_items`, `discrepancies`, `human_feedback` |

On startup it seeds the `erp` tables from `seed-data/` if they're empty
(idempotent — a restart logs `vendors=0,skus=0,...` and changes nothing).

## Environment

| Variable | Req | Example | Purpose |
|---|---|---|---|
| `DATABASE_URL` | ✅ | `postgresql+psycopg://user:pass@postgres:5432/invoice_auditor` | ERP schema access |

That's the only one. No AWS credentials, no Redis, no Qdrant.

## Run

With Compose (from the repo root):

```bash
docker compose up --build mock-erp
```

Standalone, against a running postgres:

```bash
cd mock-erp
docker build -t invoice-mock-erp:1.0 .

docker run --rm --name invoice-mock-erp \
  --network aug26-sp1-l1-fa3-proj-group-30_invoice_network \
  -p 8001:8000 \
  -e DATABASE_URL="postgresql+psycopg://user:pass@postgres:5432/invoice_auditor" \
  invoice-mock-erp:1.0
```

Locally without Docker:

```bash
cd mock-erp
python3.11 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL="postgresql+psycopg://user:pass@localhost:5432/invoice_auditor"
uvicorn app:app --host 0.0.0.0 --port 8000 --reload
```

Interactive docs: <http://localhost:8001/docs>

## API

| Method | Path | Returns |
|---|---|---|
| GET | `/health` | `{"status":"ok"}` |
| GET | `/vendor/{vendor_name}` | Vendor record, or 404 |
| GET | `/sku/{sku_code}` | SKU with unit price, or 404 |
| GET | `/po/{po_number}` | Purchase order with its line items, or 404 |

```bash
curl http://localhost:8001/po/PO-1003
```

The agent calls `/vendor` to confirm the biller exists, `/sku` to compare unit
prices against invoice line items, and `/po` to check ordered quantities. Each
miss or mismatch becomes a discrepancy row.

Vendor matching uses `vendor_name` (set by `vendor_match_field` in the agent's
`rules.yaml`), so names must match the seed data exactly.

## Layout

```
mock-erp/
├── app.py           FastAPI app, routes, startup seeding
├── config.py        Reads DATABASE_URL
├── models.py        SQLAlchemy models for the erp schema
├── seed.py          Idempotent seeding logic
├── seed-data/       Vendor, SKU and PO source data
├── requirements.txt
└── Dockerfile
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| Won't start | Postgres isn't healthy yet, or `DATABASE_URL` is wrong. |
| 404 on every lookup | Seeding didn't run — check the startup log line and that `database/init.sql` created the `erp` schema. |
| Agent can't reach it | `MOCK_ERP_URL` must use port **8000** (internal), not 8001. |
| Connection refused locally | `DATABASE_URL` still points at `postgres`, which only resolves inside Docker. Use `localhost`. |

Inspect the seeded data directly:

```bash
docker exec -it invoice-postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  -c "select vendor_name from erp.vendors;"
```

## Security

Runs as non-root `appuser`. Holds a single credential, injected from the
environment. Read-only API — no endpoint mutates ERP data.

> `config.py` imports `python-dotenv`, which isn't in `requirements.txt` — it
> currently installs transitively via `uvicorn[standard]`. Add it explicitly so
> the build doesn't break if that transitive dependency changes.
