# LedgerDrift

Contract-to-cash revenue leakage intelligence. Continuously reconciles what a
customer agreed to pay (contracts) against what they were actually billed
(invoices), and surfaces every discrepancy as a dollar-quantified,
evidence-backed recovery case. See [Improved_Version.md](Improved_Version.md)
(Rev 3) for the full product spec this build follows; [SKILL.md](SKILL.md) is
the earlier revision kept for history.

### Two-track architecture

Unstructured contract text and structured invoice/CRM data are handled by
two genuinely different pipelines that converge at the entitlement graph:

- **Contracts (unstructured)** → LLM structured extraction
  (`app/services/extraction.py`) → verification.
- **Invoices/CRM (structured)** → plain-Python normalization
  (`app/services/connectors/`) — **never** routed through the LLM. This
  invariant is enforced by a static import check in
  `tests/test_architecture_invariants.py`.

### Two separate review gates

The two review points serve different people and must never be merged into
one:

| | Verification Queue (Gate 1) | Finance Review Queue (Gate 2) |
|---|---|---|
| Runs | Right after LLM extraction | After a recovery case is generated |
| Asks | Is this extraction probably correct? | Is this worth pursuing? |
| Owner | Contract ops | Finance / AR |
| UI | `/review` | `/cases` |
| Blocks | Bad data from ever entering the entitlement graph | Bad cases from ever reaching a customer; dismissing requires a reason code (`dismiss_reason`) that's the future training signal for leakage scoring |

## Stack

- **Backend**: Python, FastAPI, PostgreSQL, SQLAlchemy + Alembic, Redis, Celery
- **Frontend**: React + TypeScript (Vite)
- **Extraction**: Claude (Anthropic), GPT-4.1 (OpenAI), or Cohere (free trial key) — structured tool-calling/JSON-schema output only
- **Leakage ranking**: scikit-learn (XGBoost-ready) on top of confirmed discrepancies

## Quickstart

```bash
cp .env.example .env
# set LLM_PROVIDER to anthropic | openai | cohere and fill in the matching
# API key to use a real LLM. Cohere is the free-tier-friendly option — a
# trial key from dashboard.cohere.com works at no cost (rate-limited).
# Leave all keys blank to use the deterministic mock extractor for local dev/demo.

docker-compose up --build
```

- Backend: http://localhost:8000 (docs at `/docs`)
- Frontend: http://localhost:5173
- Postgres/Redis run as their own containers; `worker`/`beat` run the Celery
  pipeline (contract extraction + daily reconciliation sweep).

Apply the initial schema once Postgres is up:

```bash
docker-compose exec backend alembic upgrade head
```

## How a demo run works (Definition of Done)

1. Sign up (`/login` page) — creates an org + user.
2. **Ingestion** tab: create a customer, upload a contract (PDF/text) and an
   invoice CSV (`invoice_date, description, quantity, unit_price, amount`).
3. The contract is picked up by the Celery worker, run through the
   extraction + verification pipeline (`app/services/pipeline.py`), and each
   term gets a confidence score. High-confidence terms auto-approve; the rest
   land in the **Verification queue** tab (Gate 1) with the exact source
   clause shown.
4. Approve/reject queued terms, then click **Run reconciliation** for the
   customer.
5. Discrepancies appear in the **Finance review queue** (Gate 2), ranked by
   dollar impact and confidence, each linking back to its source clause and
   invoice line item.
6. Confirm, adjust, or dismiss a case from its detail page — dismissing
   requires picking a reason code, not just a status flip.

## Keeping demo data clean

Development/testing tends to leave stray contracts and invoices under
whatever customer was selected at the time. Two rules keep this from
bleeding into a real demo:

1. **Always prefix test customer names with `Test`** (see `testing_docs/`)
   — never reuse a real/demo customer name for throwaway data.
2. Before a demo, reset any customer's data (or all of it) with
   `backend/scripts/reset_demo_data.py`:

```bash
# see what exists
docker compose exec backend python scripts/reset_demo_data.py --list

# wipe one customer's contracts/invoices/terms/cases, keep the customer
docker compose exec backend python scripts/reset_demo_data.py --customer "Globex Corp" --yes

# fully remove every "Test *" customer, including the customer record
docker compose exec backend python scripts/reset_demo_data.py --customer-prefix "Test" --delete-customer --yes
```

## Project layout

```
backend/
  app/
    core/        settings, JWT/password hashing
    db/          SQLAlchemy session + declarative base
    models/      Section 6 data model (contracts, terms, invoices, cases, ...)
    schemas/     Pydantic request/response models
    api/routes/  FastAPI routers (auth, customers, contracts, invoices,
                 reconciliation, cases)
    services/
      extraction.py    LLM structured-output extraction (Section 5, step 1)
      confidence.py    rules-based sanity checks + combined confidence score
      pipeline.py      extraction -> confidence -> routing, end to end
      reconciliation.py  diff engine: entitlements vs. invoice line items
      scoring.py       scikit-learn leakage ranking (impact + confidence)
      connectors/      pluggable invoice sources (csv, hubspot)
    workers/     Celery app + tasks (contract processing, scheduled recon)
  alembic/       migrations
  scripts/       reset_demo_data.py — clear a customer's ingestion data
                 before a demo
  tests/         unit tests for confidence, mock extraction, reconciliation,
                 scoring, and the two-track architecture invariant
frontend/
  src/
    api/         typed fetch client
    auth/        JWT auth context
    pages/       Ingestion, Verification queue (Gate 1), Finance review
                 queue (Gate 2), Case detail
```

## Local development without Docker

Backend:

```bash
cd backend
python -m venv .venv && .venv/Scripts/activate  # or source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload
# in separate shells:
celery -A app.workers.celery_app worker --loglevel=info
celery -A app.workers.celery_app beat --loglevel=info
```

Frontend:

```bash
cd frontend
npm install
npm run dev
```

Tests (no live DB/Redis/LLM required — confidence, mock-extraction,
reconciliation-matching, and scoring logic are covered with plain unit
tests):

```bash
cd backend
pytest
```

## What's deliberately not here

Per Improved_Version.md Section 10: no dbt, no sentence-transformer
embeddings, no Kubernetes, no Temporal, no SSO, no NetSuite/SAP connectors.
The only live ERP/CRM connector wired up is HubSpot
(`app/services/connectors/hubspot_connector.py`); CSV upload is the primary
ingestion path for the MVP demo.

Also not built (mentioned narratively in Section 5.1 but outside the
concrete phase checklist): actually writing a draft invoice adjustment back
to the ERP on "confirm". No connector in this codebase has ERP write access
— `confirm` records the business decision; wiring that decision back into a
real ERP is a distinct, undefined-scope integration to pick up later.
