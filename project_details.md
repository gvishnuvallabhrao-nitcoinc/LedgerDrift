# LedgerDrift — Project Details

## 1. What it is

LedgerDrift is a **contract-to-cash revenue leakage intelligence** product.
It continuously reconciles what a customer *agreed to pay* (from signed
contracts) against what they were *actually billed* (from ERP/CRM invoice
data), and surfaces every discrepancy as a dollar-quantified,
evidence-backed **recovery case**.

The product is the *continuous reconciliation + verification loop* — not a
document store and explicitly not a "chat with your contracts" chatbot
(that is a stated non-goal, see §8).

**Buyer / value prop**: CFO / Controller / VP Finance at a mid-market
company ($20M–$500M revenue). Pitch is recovering 1–3% of ARR lost to
un-applied escalators, expired discounts still being honored, missed CPI
adjustments, and un-billed contract line items. Because every recovery case
is effectively "you under-billed a real customer," a wrong claim
(hallucinated %, misread clause) costs trust with the buyer — which is why
the verification layer described below is treated as non-negotiable, not
a nice-to-have.

Two governing docs live at the repo root:
- **`Improved_Version.md`** (Rev. 3) — the current, authoritative product/
  engineering spec. Defines the two-track architecture, the two review
  gates, data model, API surface, phased build order, and explicit
  deferrals/non-goals.
- **`SKILL.md`** — the earlier (Rev. 1/2) spec, kept only for history.

## 2. Core architecture — two tracks converging

Contract text is unstructured and needs LLM extraction; CRM/ERP invoice
data is already structured and only needs normalization. These are
deliberately kept as two separate pipelines that converge at an
"entitlement graph":

```
Contracts (unstructured PDF/text)        CRM + ERP (structured data)
            │                                       │
            ▼                                       ▼
   LLM Contract Extraction              Data Connectors + Normalization
   (app/services/extraction.py)         (app/services/connectors/)
            │                                       │
            ▼                                       │
   Confidence Verification Layer                    │
   (app/services/confidence.py)                     │
            │                                       │
            ▼                                       │
      Entitlement Graph  ◀────────────────────────────┘
      (ContractTerm rows, review_status=approved)
            │
            ▼
      Reconciliation / Invoice Diff Engine
      (app/services/reconciliation.py)
            │
            ▼
      Leakage Scoring (scikit-learn, XGBoost-ready)
      (app/services/scoring.py)
            │
            ▼
      Recovery Cases (with evidence attached)
            │
            ▼
   Finance Review Queue (confirm / adjust / dismiss)
```

**Invariant**: invoice/CRM/reconciliation code must never import the LLM
extraction path. This isn't just a convention — it's statically enforced
by `backend/tests/test_architecture_invariants.py` via AST import
inspection, so a future change that accidentally routes structured data
through the LLM fails CI rather than failing silently.

## 3. Two separate review gates (do not merge)

The spec is explicit that these serve different people and different
questions, and the codebase keeps them structurally distinct:

| | Verification Queue (Gate 1) | Finance Review Queue (Gate 2) |
|---|---|---|
| Runs | Right after LLM extraction | After a recovery case is generated |
| Asks | Is this extraction probably correct? | Is this worth pursuing? |
| Owner | Contract ops | Finance / AR |
| Frontend route | `/review` (`ReviewQueuePage.tsx`) | `/cases` (`CasesPage.tsx`, `CaseDetailPage.tsx`) |
| Blocks | Bad data from ever entering the entitlement graph | Bad cases from ever reaching a customer; dismissing requires a `dismiss_reason` code — future training signal for leakage scoring |

## 4. Tech stack

| Layer | Choice |
|---|---|
| Backend | Python, FastAPI |
| Database | PostgreSQL (SQLAlchemy 2.0 + Alembic migrations) |
| Cache / queue broker | Redis |
| Background jobs | Celery (worker + beat, Redis-backed) |
| Contract extraction | LLM — Claude (Anthropic), GPT-4.1 (OpenAI), or Cohere (free-tier friendly); structured tool-calling/JSON-schema output only, never free-text/regex parsing |
| Leakage ranking | scikit-learn (`MinMaxScaler`-based today, documented as the swap-in point for a trained XGBoost regressor once labeled outcome data exists) |
| Auth | JWT + OAuth2 password flow, org-scoped multi-tenancy on every route |
| Frontend | React 18 + TypeScript, Vite, React Router |
| Deployment (MVP) | Docker Compose — postgres, redis, backend, worker, beat, frontend |

Explicitly **not** used in the MVP (see §8): dbt, sentence-transformer
embeddings, Kubernetes, Temporal, SSO/SAML.

## 5. Data model (`backend/app/models/`)

- **`Organization`** / **`User`** — JWT auth, multi-tenant org scoping.
- **`Customer`** — the entity contracts and invoices both belong to;
  carries a `currency` field (ISO code) used throughout for correct
  `Intl.NumberFormat`-based display.
- **`Contract`** — `id, customer_id, source_file, uploaded_at, status`.
- **`ContractTerm`** (the "entitlement graph") — `term_type` (price |
  escalator | discount | entitlement), `value`, `unit`, `effective_date`
  (nullable — see §7 bug notes), `no_expiration`, `product_name`,
  `confidence_score`, `source_clause_text`, `source_location`,
  `review_status` (auto_approved | pending_review | approved | rejected).
- **`Invoice`** — `customer_id`, `source_system` (csv | hubspot | xero |
  quickbooks | salesforce | netsuite | sap), `invoice_date`, `line_items`
  (jsonb), `raw_payload`, `source_file` (nullable — persisted original
  upload for CSV; null for Xero-synced rows, which keep their evidence in
  `raw_payload` instead).
- **`ReconciliationRun`** — `customer_id, run_at, status, error`.
- **`RecoveryCase`** — `customer_id, contract_term_id, invoice_id,
  expected_amount, billed_amount, delta_amount, confidence_score, status`
  (open | in_review | resolved | dismissed), `dismiss_reason` (enum:
  not_a_leak | immaterial_amount | customer_relationship | duplicate |
  other), `evidence` (jsonb — clause text, invoice line refs, and a
  step-by-step `calculation_breakdown`), `created_at`.
  - Idempotent by a DB unique constraint on
    `(contract_term_id, invoice_id)` — a reconciliation run can be
    re-triggered freely without ever creating duplicate cases; an existing
    still-`open` case is instead updated in place with freshly computed
    numbers (resolved/dismissed cases are left untouched, since a human
    already made a call on those).
  - `delta_amount = expected − billed` by convention: positive =
    under-billed = recoverable, negative = over-billed = customer owed a
    credit. Documented explicitly in code so it doesn't get "fixed" by
    mistake.

## 6. Backend structure (`backend/app/`)

```
core/        settings (pydantic-settings), JWT/password hashing (bcrypt direct, not passlib)
db/          SQLAlchemy session + declarative base
models/      the data model above
schemas/     Pydantic request/response models
api/routes/  FastAPI routers: auth, customers, contracts, invoices,
             reconciliation, cases
services/
  extraction.py    LLM structured-output extraction (Anthropic / OpenAI /
                    Cohere), plus a deterministic mock extractor used when
                    no LLM key is configured — keeps the whole pipeline
                    testable/demoable fully offline
  confidence.py    rules-based sanity checks (plausible value ranges by
                    unit, date parsing, currency-code recognition,
                    percent-vs-fraction) + model confidence -> one score;
                    CRITICAL_CHECKS hard-cap the score, CONTEXTUAL_CHECKS
                    (date-related) don't
  pipeline.py      extraction -> confidence -> auto_approve/pending_review
                    routing, end to end
  reconciliation.py  diff engine: matches approved entitlements to invoice
                    line items per customer (word-overlap fallback
                    matching, not just literal price/discount/unit
                    keywords), applies escalator/discount terms
                    (percent- vs currency-denominated), dedupes identical
                    duplicate-uploaded clauses, and opens/updates
                    RecoveryCase rows. Adjustment terms are bounded two
                    ways so they can't double-count what a price schedule
                    already states: `_is_superseded_by_later_price` stops a
                    dated discount/escalator applying past a newer price
                    term, and `_price_is_scheduled_successor` suppresses
                    escalators entirely when the applied price is itself a
                    later entry in an explicit per-year schedule (see the
                    arithmetic invariants below)
  scoring.py       scikit-learn leakage ranking (impact + confidence)
  cache.py         Redis caching of parsed contract text (skip re-calling
                    the LLM on re-upload)
  storage.py       saves/reads uploaded contract & invoice files
  document_text.py  PDF (pypdf) / text extraction from uploads
  connectors/      pluggable InvoiceConnector interface:
                    - csv_connector.py — primary MVP ingestion path
                    - hubspot_connector.py — closed-won deals -> invoice
                      line items (built, not wired to a route)
                    - xero_connector.py — live-verified Accounting API
                      connector (see §7)
workers/     Celery app + tasks: async contract processing on upload,
             on-demand reconciliation, and a daily 2am scheduled sweep
```

### Reconciliation arithmetic invariants (all live-discovered — don't "simplify")

Every rule below exists because a real contract produced a confidently
wrong dollar figure without it, and each is pinned by a regression test in
`test_reconciliation.py`. They share one theme: **a stated figure is
authoritative over a figure this engine can re-derive.**

| Rule | Why it exists |
|---|---|
| An explicit per-year price schedule wins over a restated escalator (`_price_is_scheduled_successor`) | A contract carried a schedule (Y1 $17,000 / Y2 $21,000 / Y3 $22,050) *and* a separate "5% annual escalation" term. The Year 2 invoice computed $21,000 × 1.05 = **$22,050** instead of the schedule's own **$21,000** — the schedule already bakes in the escalation. An escalator is suppressed when the applied price is a later schedule entry (some other matched price term is dated strictly earlier). A single base price + escalator — the ordinary "derive future years from the base rate" case — is deliberately untouched. |
| A dated discount/escalator stops at the next dated price term (`_is_superseded_by_later_price`) | The schema has a start date but no end date, so a "Year 1 Discount" kept reducing every later year forever. |
| Duplicate identical clauses collapse to one (`_dedupe_identical_clauses`) | The same contract PDF uploaded twice applied its discount twice ($18,000 → $10,800 instead of $14,400). Deliberately an exact-duplicate check, not dedupe-by-value: two genuinely different terms sharing a value must both still apply. |
| Discounts are percent- *or* currency-denominated | A `unit="usd"`, `value=3600` discount was treated as a **3600%** discount. |
| Ties on price date prefer the higher value (`_latest_price_term`) | When a contract states both a gross and an already-net figure for one date, the lower one likely has a discount baked in — picking it double-counts once the discount term also applies. |
| Cross-currency comparisons are refused, not computed | See the currency guard in §5/§9 — a confident wrong number (~83x off) is worse than no number. |

### API surface (mounted in `app/main.py`)

Routers: `auth`, `customers`, `contracts`, `invoices`, `reconciliation`,
`cases` (plus a plain `/health` check). Notably includes, beyond the
original spec's checklist:
- `GET /contracts/{id}/file`, `GET /contracts/terms/{term_id}` — serve the
  original uploaded document and resolve a term back to its contract, so a
  reviewer can check the AI's quoted clause against the real file instead
  of trusting it on faith.
- `GET /invoices/{id}`, `GET /invoices/{id}/file` — single-invoice detail
  and original-file/raw-payload viewing (CSV bytes or pretty-printed Xero
  JSON, depending on `source_system`).
- `POST /invoices/sync/xero`, `GET /invoices/xero/contacts` — Xero sync and
  contact-discovery (see §7).
- `GET /reconciliation/runs` — run history (status, cases created, error),
  polled live by the Ingestion page.

## 7. Connectors (Phase 5)

- **CSV** — the MVP's primary invoice ingestion path.
- **HubSpot** — built (closed-won deals → invoice line items) but never
  wired into a live route or tested end-to-end.
- **Xero** — the one connector that's both wired into a real endpoint and
  **verified live** against a real Xero developer-sandbox demo company, not
  just mocks. Notable findings from that live verification (all documented
  in `README.md` and `CHANGELOG.md`):
  - Xero's `GET /Invoices` list endpoint always returns `LineItems: []`
    even for invoices with a real nonzero `Total`; the connector now does a
    list call for IDs followed by a per-invoice detail fetch (same pattern
    `HubSpotConnector` already used).
  - Without a `Contact.Name` filter, the connector originally pulled every
    invoice in the whole Xero org and let the frontend attribute all of
    them to whichever customer happened to be selected — fixed by filtering
    server-side on `Contact.Name` and requiring an exact
    LedgerDrift-customer-name ↔ Xero-contact-name match (a disclosed,
    hand-configured single-tenant tradeoff, not a full per-customer OAuth
    app).
  - Deduplicates re-synced invoices against `raw_payload["InvoiceID"]`.
  - Takes an already-obtained OAuth2 access token + tenant id rather than
    implementing the full authorization-code flow itself (the initial
    browser consent is still a one-time manual step — deliberately deferred).
    Token *refresh*, however, is now automatic: `app/services/xero_auth.py`
    stores the rotating token set in the `xero_tokens` DB table and refreshes
    it proactively (on expiry) and reactively (on a stray 401) before every
    sync, so the 30-minute access-token lifetime no longer surfaces as a 502.
    The DB is the source of truth for the rotating refresh token; `.env`'s
    `XERO_REFRESH_TOKEN` is only a bootstrap/recovery seed. The host-side
    `backend/scripts/refresh_xero_token.sh` remains for bootstrap and for
    re-seeding after a genuinely dead refresh token, not routine expiry.
  - `list_invoiced_contacts()` / `GET /invoices/xero/contacts` lets a user
    discover which Xero contacts have invoices and create a matching
    LedgerDrift customer, instead of having to already know a contact's
    exact name to reach their data.

NetSuite and SAP connectors are explicitly out of scope until a real
customer needs one (see §8).

## 8. Explicit non-goals / deferred (per `Improved_Version.md` §9–10, 12)

Not built, and documented as intentional: dbt, sentence-transformer
embeddings, Kubernetes, Temporal, SSO/SAML, NetSuite/SAP connectors, a
chat/Q&A interface over contracts, general-purpose document search,
replacing the CLM/ERP system, and manual data entry as a primary workflow.
Also not built: writing a draft invoice adjustment back to the ERP on
"confirm" — no connector in this codebase has ERP write access; `confirm`
only records the business decision.

## 9. Frontend (`frontend/src/`)

React + TypeScript (Vite), React Router. Pages:
- **`LoginPage.tsx`** — signup/login, full marketing landing page (hero,
  4-step flow diagram, stats band, feature grid), plus a dev-only
  "Dev quick login" button (gated on `import.meta.env.DEV`, stripped from
  production builds).
- **`UploadPage.tsx`** (Ingestion) — create customers (with currency
  selector), upload contracts and invoice CSVs, "Discover Xero contacts" /
  "Sync from Xero", trigger reconciliation, live-polls (3s) for
  contract/invoice/reconciliation-run status and shows a run history list.
- **`ReviewQueuePage.tsx`** — Gate 1, approve/reject pending contract terms
  with the exact source clause shown.
- **`CasesPage.tsx`** — Gate 2, dollar-ranked Finance Review Queue table
  with Customer and Kind (recoverable/over-billed) columns, per-currency
  grouped totals. `deltaKind()` in `api/types.ts` is the single source of
  the Kind label + colour: **Recoverable** (positive delta = under-billed =
  money on the table) is yellow, **Over-billed** (negative delta = customer
  owed a credit) is red. Recoverable deliberately no longer borrows the
  green `resolved` badge styling — green read as "done" for a case that
  actually needs chasing.
- **`CaseDetailPage.tsx`** — full evidence: source clause (+ "View original
  contract" file viewer), invoice line items (+ original invoice
  viewer), a "How this was calculated" step-by-step breakdown table, and
  confirm/adjust/dismiss actions (dismiss requires a reason code).

`api/client.ts` / `api/types.ts` — typed fetch client; treats any 401
outside `/auth/` as an expired LedgerDrift session and auto-logs out (which
is why the Xero-token-expiry case deliberately returns 502, not 401 — see
`CHANGELOG.md`); `formatCurrency()` renders every amount in the relevant
customer's actual currency via `Intl.NumberFormat`, not a hardcoded `$`.

## 10. Testing

`backend/tests/` — unit tests requiring no live DB/Redis/LLM:
`test_confidence.py`, `test_extraction_mock.py`, `test_extraction_routing.py`,
`test_reconciliation.py`, `test_scoring.py`, `test_xero_connector.py`
(mocked HTTP via `httpx.MockTransport`), and
`test_architecture_invariants.py` (the static two-track import-boundary
check described in §2).

`testing_docs/` — sanitized synthetic fixtures (`contracts/`, `invoices/`)
for manually exercising the full Ingestion → Verification Queue →
Reconciliation → Finance Review Queue flow, with a documented table of
expected `expected_amount`/`billed_amount`/`delta_amount` per pairing.
Convention: always prefix throwaway test customers with `Test` (one
customer per contract/invoice pair — reconciliation matches *all* of a
customer's approved terms against *all* of their invoices, so mixing
pairs under one customer cross-contaminates results) and clean up via
`backend/scripts/reset_demo_data.py`.

## 11. How a demo run works (Definition of Done)

1. Sign up on `/login` — creates an org + user.
2. **Ingestion** tab: create a customer, upload a contract (PDF/text) and
   an invoice CSV (`invoice_date, description, quantity, unit_price,
   amount`).
3. Celery picks up the contract, runs it through extraction + confidence
   scoring; high-confidence terms auto-approve, the rest land in the
   **Verification queue** (Gate 1) with the exact source clause shown.
4. Approve/reject queued terms; reconciliation now also fires
   automatically on approval/auto-approval (not just via the manual "Run
   reconciliation" button or the daily Celery-beat sweep).
5. Discrepancies appear in the **Finance review queue** (Gate 2), ranked by
   dollar impact and confidence, each linking back to its source clause,
   the invoice line item, and a full calculation breakdown.
6. Confirm, adjust, or dismiss a case — dismissing requires a reason code.

## 12. Notable state as of the latest changes (2026-07-16)

### Session of 2026-07-16

- **Escalator double-counted on top of an explicit price schedule** — the
  evidence panel for a Year 2 invoice (2025-04-01) showed the correct
  source clause (*"Year 2: $21,000"*) and then applied a further +5%, so
  the expected amount rendered as **$22,050** where the schedule itself
  says **$21,000**. Root cause: both the Year 2 price term and a separate
  "5% annual escalation" term matched the line, and `apply_matched_terms`
  applied the escalator on top of a figure that already included it. The
  existing `_is_superseded_by_later_price` guard missed it because it only
  catches escalators dated *strictly before* a later price — here the
  schedule entry and the escalation share an effective date. Fixed with
  `_price_is_scheduled_successor` (see the arithmetic invariants in §6);
  the contract now reconciles as intended — Y1 $17,000 ✅, Y2 expected
  $21,000 vs $19,500 billed = **$1,500 recoverable**, Y3 $22,050 ✅.
  Regression test:
  `test_expected_amount_does_not_stack_escalator_on_an_explicit_price_schedule`.
- **"Recoverable" recoloured yellow** — the Kind badge previously reused
  the green `resolved` styling, so a case needing action looked settled.
  `deltaKind()` now returns dedicated `recoverable` / `overbilled` classes
  (a new `--warning` token backs the amber delta figure); over-billed stays
  red. See §9.
- **Xero token refresh** — ran the documented fast path
  (`backend/scripts/refresh_xero_token.sh` + `docker compose up -d
  --force-recreate backend worker`) after a sync failure; verified against
  the live API (`GET /connections` → 200). Note the runbook lives at
  `XERO_TOKEN_REFRESH.md`, and `--force-recreate` is required because
  `docker compose restart` does not reread `.env`.

Reconciliation changes take effect on the *next* run: an existing `open`
case is only recomputed when reconciliation is re-triggered for that
customer, so a fix like the escalator one above needs a re-run before the
Finance Review Queue reflects it.

### Earlier session (2026-07-09)

Per `CHANGELOG.md`, that working session fixed a string of
real, live-discovered bugs (not hypothetical edge cases) in roughly this
order: currency-denominated vs. percent-denominated discount handling in
both confidence scoring and reconciliation math; a stale recovery case not
being refreshed after late term approval; Xero invoice misattribution
across customers; Xero connector empty-line-items; duplicate-invoice
sync; hardcoded `$` currency display; a matching heuristic too narrow for
real invoice wording; reconciliation not auto-triggering on term approval;
a duplicate-contract-upload double-counting a discount; and a raw
`TypeError: Failed to fetch` (actually an unhandled 401 from an expired
Xero token, masked by FastAPI's CORS-less default 500 response) now
surfaced as a clear 502 with an actionable message. Every fix in the log
is paired with a live/Playwright verification note and, where applicable,
a regression test — this is the project's working convention, not
incidental.
