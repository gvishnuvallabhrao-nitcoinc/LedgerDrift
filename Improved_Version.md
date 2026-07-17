# LedgerDrift — Contract-to-Cash Revenue Leakage Intelligence

Project specification for Claude Code. This is the single source of truth for
what to build, in what order, and why. Read it fully before writing code.
When a decision isn't covered here, prefer the simplest option that keeps the
4–8 week MVP window intact — do not silently add infrastructure.

**Rev. 3** — corrected to a two-track pipeline (unstructured contract text vs.
structured CRM/ERP data), split the single review step into two distinct
review points, and added concrete repo structure, API surface, and a
phase-by-phase task checklist.

---

## 1. What This Product Does

LedgerDrift continuously reconciles what a customer **agreed to pay** (from
signed contracts) against what they were **actually billed** (from ERP
invoices), and surfaces every discrepancy as a dollar-quantified,
evidence-backed recovery case.

The product is the **continuous reconciliation + verification loop**, not
document storage and not a chatbot. Never build a "chat with your contracts"
feature — that is explicitly out of scope and contradicts the product thesis.

### 1.1 Architecture — Two Tracks Converging

Contract text is unstructured and needs LLM extraction. CRM/ERP data is
already structured and only needs normalization — do not route it through the
LLM. The two tracks converge at the entitlement graph.

```
Contracts (unstructured PDF/text)        CRM + ERP (structured data)
            │                                       │
            ▼                                       ▼
   LLM Contract Extraction              Data Connectors + Normalization
            │                                       │
            ▼                                       │
   Confidence Verification Layer                    │
   (data-quality gate — Section 5)                  │
            │                                       │
            ▼                                       │
      Entitlement Graph  ◀────────────────────────────┘
            │
            ▼
      Invoice Diff Engine
            │
            ▼
      Leakage Scoring  (scikit-learn / XGBoost)
            │
            ▼
      Recovery Cases  (with evidence attached)
            │
            ▼
   Finance Review Queue  (confirm / adjust / dismiss —
   a business decision, distinct from the data-quality
   gate above; see Section 5.1)
```

**Do not merge the two review points.** They serve different people and
different purposes:

| | Confidence Verification Layer | Finance Review Queue |
|---|---|---|
| Runs | Right after LLM extraction | After leakage scoring produces a case |
| Checks | Is the extracted term probably correct? | Is this a real, worth-pursuing recovery? |
| Owner | Contract ops / onboarding | Finance / AR |
| Blocks | Bad data from ever entering the entitlement graph | Bad cases from ever reaching a customer |

---

## 2. Business Context (do not lose this while building)

- **Buyer:** CFO / Controller / VP Finance at a mid-market company
  ($20M–$500M revenue).
- **Value prop:** recovers 1–3% of ARR lost to un-applied escalators, expired
  discounts still being honored, missed CPI adjustments, and un-billed
  contract line items.
- **Why this matters for engineering decisions:** every recovery case this
  system generates is effectively an accusation that Finance under-billed a
  real customer. A wrong claim (hallucinated escalation %, misread clause)
  costs trust with the exact buyer persona the company depends on. This is
  why the **verification layer is not optional** — see Section 5.
- **90-day ROI requirement:** the first demo must produce a real, correctly
  evidenced dollar figure from the customer's own data within days of
  connecting, not weeks.

---

## 3. Team & Timeline Constraints

- 2–5 engineers total.
- First paying/design-partner customer within 6 months.
- MVP must be demoable in **4–8 weeks**.
- Do not build for scale you don't have yet. If a component isn't needed to
  ship the MVP demo, it goes in Section 9 ("Deferred"), not in the sprint.

---

## 4. Tech Stack (use exactly this; don't substitute without a strong reason)

| Layer | Choice | Notes |
|---|---|---|
| Frontend | React + TypeScript | Review console + recovery-case dashboard |
| Backend | Python, FastAPI | REST API, async where it touches LLM/ERP calls |
| Database | PostgreSQL | Source of truth: entitlements, invoices, cases |
| Cache / queue broker | Redis | Caches parsed contract results; Celery broker |
| Background jobs | Celery (Redis-backed) | Daily reconciliation, contract processing, alerts |
| Contract extraction | LLM (Claude or GPT-4.1) | Structured-output extraction — contracts only, never invoices/CRM data |
| Leakage scoring | scikit-learn / XGBoost | Ranks confirmed discrepancies by confidence/impact — NOT clause parsing |
| Auth | JWT + OAuth2 | No SSO in MVP (see Section 9) |
| Deployment | Docker, single managed Postgres + Redis instance | No Kubernetes in MVP (see Section 9) |
| Transform/normalization | Plain Python functions | No dbt in MVP (see Section 9) |

**Explicitly do not use in MVP:** dbt, sentence-transformer embeddings,
Kubernetes, Temporal, SSO/SAML providers. See Section 9 for when to revisit
each.

---

## 5. The Verification Layer (critical — read before building extraction)

LLMs will hallucinate or misread contract terms sometimes. This system must
never let an unverified LLM extraction become a customer-facing dollar claim.
Build extraction and verification as one inseparable pipeline:

1. LLM extracts structured terms from contract text (price, escalators,
   discounts, entitlements, effective dates) using structured output
   (function calling / JSON schema — do not parse free text with regex).
2. Every extracted field gets a **confidence score**:
   - Model-reported confidence/logprob signal where available, PLUS
   - A rules-based sanity check (e.g., escalation % in a plausible range,
     dates parse, currency matches contract currency).
3. Every extracted field stores:
   - the exact source clause text (span/snippet),
   - a pointer to the contract page/section it came from,
   - the confidence score.
4. Routing:
   - **High confidence** → entitlement is written to the entitlement graph
     and becomes eligible for reconciliation.
   - **Low confidence** → routed to the confidence-verification queue in the
     UI. No recovery case can open from a low-confidence entitlement until a
     human (contract ops) approves it.

### 5.1 Finance Review Queue (the second, separate gate)

Once the diff engine and leakage scoring produce a recovery case from
approved entitlements, it lands in a **second, separate** queue for Finance:

- Every case shown here must display: the source clause text, the contract
  reference, the specific invoice line item(s), and the dollar delta — so
  Finance can verify in one click without trusting the model blindly.
- Finance actions: confirm (→ triggers the draft invoice adjustment),
  adjust (→ edit the dollar amount before confirming), or dismiss (→
  archive with a reason code, which should feed back into future scoring).

This is the single most important non-negotiable requirement in this spec.
Do not ship a version where extracted numbers flow straight into a
customer-facing case without both checkpoints.

---

## 6. Data Model (starting point — extend as needed, keep it normalized)

```
contracts
  id, customer_id, source_file, uploaded_at, status

contract_terms  (the "entitlement graph")
  id, contract_id, term_type (price | escalator | discount | entitlement),
  value, unit, effective_date, confidence_score, source_clause_text,
  source_location, review_status (auto_approved | pending_review | approved | rejected)

invoices
  id, customer_id, source_system (csv | quickbooks | salesforce | hubspot | netsuite | sap),
  invoice_date, line_items (jsonb), raw_payload

reconciliation_runs
  id, customer_id, run_at, status

recovery_cases
  id, customer_id, contract_term_id, invoice_id, expected_amount,
  billed_amount, delta_amount, confidence_score, status (open | in_review | resolved | dismissed),
  dismiss_reason, evidence (jsonb: clause text + invoice line refs), created_at

users / auth
  standard JWT-based user + org model
```

---

## 7. Repo Structure

```
ledgerdrift/
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI entrypoint
│   │   ├── api/
│   │   │   ├── contracts.py        # upload, list, get extraction status
│   │   │   ├── invoices.py         # upload, list
│   │   │   ├── entitlements.py     # review queue endpoints (Section 5)
│   │   │   ├── recovery_cases.py   # finance review queue endpoints (5.1)
│   │   │   └── auth.py
│   │   ├── extraction/
│   │   │   ├── llm_client.py       # structured-output LLM calls
│   │   │   ├── confidence.py       # scoring + sanity checks
│   │   │   └── prompts.py
│   │   ├── connectors/
│   │   │   ├── csv_connector.py    # Phase 1
│   │   │   └── salesforce_connector.py  # Phase 5 (pick one for MVP)
│   │   ├── reconciliation/
│   │   │   ├── diff_engine.py
│   │   │   └── leakage_scoring.py  # scikit-learn/XGBoost
│   │   ├── models/                 # SQLAlchemy models mirroring Section 6
│   │   ├── tasks/                  # Celery tasks
│   │   └── db.py
│   ├── tests/
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── pages/
│   │   │   ├── ContractUpload.tsx
│   │   │   ├── VerificationQueue.tsx   # Section 5 review UI
│   │   │   ├── RecoveryCaseQueue.tsx   # Section 5.1 review UI
│   │   │   └── Dashboard.tsx
│   │   ├── api/                    # typed API client
│   │   └── components/
│   ├── package.json
│   └── tsconfig.json
├── docker-compose.yml               # postgres, redis, backend, frontend
├── .env.example
└── SKILL.md                         # this file
```

---

## 8. Core API Surface (MVP)

```
POST   /contracts                 upload contract (PDF/text)
GET    /contracts/{id}            status + extracted terms
GET    /entitlements/review-queue list low-confidence terms pending review
POST   /entitlements/{id}/approve approve → eligible for reconciliation
POST   /entitlements/{id}/reject

POST   /invoices                  upload invoice (CSV in MVP)
GET    /invoices/{id}

POST   /reconciliation/run        trigger a reconciliation run (also runs on Celery schedule)
GET    /recovery-cases            dollar-ranked queue
GET    /recovery-cases/{id}       full evidence detail
POST   /recovery-cases/{id}/confirm
POST   /recovery-cases/{id}/adjust
POST   /recovery-cases/{id}/dismiss
```

---

## 9. Build Order & Checklist (4–8 weeks)

> **Status as of 2026-07-16.** Ticked against the code, not from memory.
> Phases 1–3 are complete. Phase 4 is complete except **alerting**, which was
> never built. Phase 5 is met by the **Xero** connector. This checklist records
> delivery only; the design intent above it is deliberately left as written.

### Phase 1 — Ingestion foundation (Week 1–2)
- [x] PostgreSQL schema per Section 6
- [x] CSV upload for contracts (PDF/text) and invoices — fastest path to a
      working demo; do not start with a live ERP connector
- [x] Basic FastAPI CRUD + file upload endpoints
- [x] Docker Compose for local dev (postgres, redis, backend, frontend)

### Phase 2 — Extraction + verification pipeline (Week 2–4)
- [x] LLM structured-extraction pipeline (Section 5), contracts only
- [x] Confidence scoring (model signal + rules-based sanity checks)
- [x] Verification Queue UI (React/TypeScript) — Section 5 gate
- [x] Redis caching of parsed contract results so re-runs don't re-call the LLM

### Phase 3 — Reconciliation engine (Week 4–5)
- [x] Structured-data normalization for CRM/ERP (no LLM — plain Python)
- [x] Diff engine: match approved entitlements to invoice line items per
      customer, per billing cycle
- [x] scikit-learn/XGBoost leakage-confidence/impact scoring on confirmed
      discrepancies (ranking only, not parsing)
      — shipped on scikit-learn (`MinMaxScaler`); XGBoost is the documented
      swap-in once labeled outcome data exists
- [x] Recovery case generation with evidence attached

### Phase 4 — Automation + Finance review workflow (Week 5–6)
- [ ] Celery + Redis background jobs: scheduled reconciliation runs, alerting
      — **partial**: Celery worker + beat run reconciliation daily at 02:00
      and on every term approval. **Alerting was never built** — no email,
      webhook, or notification path exists anywhere in the codebase. This is
      the one unbuilt item in Phases 1–4.
- [x] Finance Review Queue UI — Section 5.1 gate, distinct from Phase 2's queue
- [x] Dollar-ranked case view; confirm / adjust / dismiss actions

### Phase 5 — First real connector (Week 6–8)
- [x] Add one real connector — Salesforce, HubSpot, QuickBooks, or Xero —
      whichever the first design partner actually uses, not all of them.
      **Shipped: Xero**, live-verified end-to-end against a real Xero demo
      company. Chosen because QuickBooks is being discontinued in India and
      Xero's developer program offers a free sandbox with no regional
      restriction, making it the only viable build-and-test target here.
      (Original wording listed only Salesforce/HubSpot/QuickBooks; Xero was
      added to the candidate list retrospectively, once it became the one
      that could actually be built and tested.)
      A `HubSpotConnector` also exists but is **not** wired to any route and
      does not count toward this item: its `hubspot_company_id` argument is
      accepted and never used (the same misattribution bug found live in
      Xero), and HubSpot deals are not invoices — one deal carries a single
      `closedate`, so per-billing-cycle reconciliation cannot work against it.
- [ ] NetSuite and SAP connectors are explicitly **post-MVP**
      — a constraint, not a deliverable: correctly still unbuilt.

---

## 10. Deferred — do not build these in MVP, and why

| Item | Why deferred | Revisit when |
|---|---|---|
| dbt | Only earns its keep normalizing 3+ source schemas; plain Python functions are faster to ship and easier for a 3-person team to own at 1–2 connectors | Once 3+ live connectors exist and normalization logic is unwieldy |
| Sentence-transformer embeddings | Solves entity-resolution/semantic search, not the extraction problem LedgerDrift has at MVP | If/when building cross-customer semantic clause search |
| SSO (Okta/Entra/SAML) | Not required to close a first design partner or hit 90-day ROI | When a real prospect's security review requires it |
| Kubernetes | Docker + single managed Postgres/Redis is enough to prove the product | After 2+ paying customers, when scaling actually matters |
| Temporal | Celery is sufficient at MVP job volume | If job orchestration complexity outgrows Celery |
| NetSuite / SAP connectors | Highest integration cost, lowest first-customer fit | After the first connector (Salesforce/HubSpot/QuickBooks) is proven |

---

## 11. Non-Functional Requirements

- Every dollar figure surfaced to a user must be traceable to source data
  (contract clause + invoice line item) — no black-box numbers.
- All LLM calls must use structured output (JSON schema / function calling),
  not free-text parsing.
- CRM/ERP data never passes through the LLM — normalization only.
- Background jobs must be idempotent — a reconciliation run can be safely
  re-triggered without creating duplicate recovery cases.
- No customer-facing recovery case is created directly from a low-confidence
  extraction without human approval (Section 5), and no case reaches a
  customer without passing Finance review (Section 5.1).

## 12. Explicit Non-Goals (out of scope for this product)

- Chat/Q&A interface over contracts.
- General-purpose document search or PDF chat.
- Replacing the CLM or ERP system — LedgerDrift reads from them, it doesn't
  replace them.
- Manual data entry as a primary workflow — ingestion must be file-upload or
  API-based, not human transcription.

## 13. Definition of Done for MVP Demo

The demo is successful when, using a real (or realistic sample) customer's
contract + invoice data:
1. A contract is uploaded and its terms are extracted with confidence scores.
2. At least one discrepancy between contract terms and billed invoices is
   correctly identified.
3. A recovery case is generated showing the exact dollar delta, the source
   clause, and the invoice line item(s).
4. A low-confidence extraction is correctly routed to the verification queue
   instead of auto-generating a case (Section 5).
5. A generated recovery case is correctly routed to the Finance Review Queue,
   distinct from the verification queue (Section 5.1), and a Finance user can
   confirm, adjust, or dismiss it.
