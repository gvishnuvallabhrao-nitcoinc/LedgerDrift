# LedgerDrift — Contract-to-Cash Revenue Leakage Intelligence

Project specification for Claude Code. This document is the single source of
truth for what to build, in what order, and why. Read it fully before writing
code. When a decision isn't covered here, prefer the simplest option that
keeps the 4–8 week MVP window intact — do not silently add infrastructure.

---

## 1. What This Product Does

LedgerDrift continuously reconciles what a customer **agreed to pay** (from
signed contracts) against what they were **actually billed** (from ERP
invoices), and surfaces every discrepancy as a dollar-quantified,
evidence-backed recovery case.

Core loop:

```
Contract (PDF/text) ──▶ LLM extraction ──▶ Entitlement record
                                               │
ERP invoices ─────────────────────────────────┤
                                               ▼
                                   Reconciliation engine (diff)
                                               │
                                               ▼
                          Confidence scoring ──▶ high confidence ──▶ Recovery case
                                       │
                                       └── low confidence ──▶ Human review queue
```

The product is the **continuous reconciliation + verification loop**, not
document storage and not a chatbot. Never build a "chat with your contracts"
feature — that is explicitly out of scope and contradicts the product thesis.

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
  ship the MVP demo, it goes in Section 8 ("Deferred"), not in the sprint.

---

## 4. Tech Stack (use exactly this; don't substitute without a strong reason)

| Layer | Choice | Notes |
|---|---|---|
| Frontend | React + TypeScript | Review console + recovery-case dashboard |
| Backend | Python, FastAPI | REST API, async where it touches LLM/ERP calls |
| Database | PostgreSQL | Source of truth: entitlements, invoices, cases |
| Cache / queue broker | Redis | Caches parsed contract results; Celery broker |
| Background jobs | Celery (Redis-backed) | Daily reconciliation, contract processing, alerts |
| Contract extraction | LLM (Claude or GPT-4.1) | Structured-output extraction of contract terms — see Section 5 |
| Leakage scoring | scikit-learn / XGBoost | Ranks confirmed discrepancies by confidence/impact — NOT clause parsing |
| Auth | JWT + OAuth2 | No SSO in MVP (see Section 8) |
| Deployment | Docker, single managed Postgres + Redis instance | No Kubernetes in MVP (see Section 8) |
| Transform/normalization | Plain Python functions | No dbt in MVP (see Section 8) |

**Explicitly do not use in MVP:** dbt, sentence-transformer embeddings,
Kubernetes, Temporal, SSO/SAML providers. See Section 8 for when to revisit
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
   - **Low confidence** → routed to a human review queue in the UI. No
     recovery case can open from a low-confidence entitlement until a human
     approves it.
5. Every recovery case shown to a user must display: the source clause text,
   the contract reference, the specific invoice line item(s), and the dollar
   delta — so Finance can verify in one click without trusting the model
   blindly.

This is the single most important non-negotiable requirement in this spec.
Do not ship a version where extracted numbers flow straight into a
customer-facing case without this checkpoint.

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
  evidence (jsonb: clause text + invoice line refs), created_at

users / auth
  standard JWT-based user + org model
```

---

## 7. Build Order (4–8 weeks, in this sequence)

**Phase 1 — Ingestion foundation (Week 1–2)**
- CSV upload for both contracts (PDF/text) and invoices. This is the fastest
  path to a working demo and first design partner — do not start with a live
  ERP connector.
- PostgreSQL schema per Section 6.
- Basic FastAPI CRUD + file upload endpoints.

**Phase 2 — Extraction + verification pipeline (Week 2–4)**
- LLM structured-extraction pipeline (Section 5).
- Confidence scoring + review queue UI (React/TypeScript).
- Redis caching of parsed contract results so re-runs don't re-call the LLM.

**Phase 3 — Reconciliation engine (Week 4–5)**
- Diff engine: match entitlements to invoice line items per customer, per
  billing cycle.
- scikit-learn/XGBoost leakage-confidence/impact scoring on top of confirmed
  discrepancies (ranking, not parsing).
- Recovery case generation with evidence attached.

**Phase 4 — Automation + review workflow (Week 5–6)**
- Celery + Redis background jobs: scheduled reconciliation runs, alerting.
- Recovery-case review console: confirm / adjust / dismiss.
- Dollar-ranked queue view for Finance users.

**Phase 5 — First real connector (Week 6–8)**
- Add Salesforce, HubSpot, or QuickBooks (whichever the first design partner
  actually uses) — pick one, not all three, for MVP.
- NetSuite and SAP connectors are explicitly **post-MVP** (Phase 3/4 of the
  product roadmap, not this build).

---

## 8. Deferred — do not build these in MVP, and why

| Item | Why deferred | Revisit when |
|---|---|---|
| dbt | Only earns its keep normalizing 3+ source schemas; plain Python functions are faster to ship and easier for a 3-person team to own at 1–2 connectors | Once 3+ live connectors exist and normalization logic is unwieldy |
| Sentence-transformer embeddings | Solves entity-resolution/semantic search, not the extraction problem LedgerDrift has at MVP | If/when building cross-customer semantic clause search |
| SSO (Okta/Entra/SAML) | Not required to close a first design partner or hit 90-day ROI | When a real prospect's security review requires it |
| Kubernetes | Docker + single managed Postgres/Redis is enough to prove the product | After 2+ paying customers, when scaling actually matters |
| Temporal | Celery is sufficient at MVP job volume | If job orchestration complexity outgrows Celery |
| NetSuite / SAP connectors | Highest integration cost, lowest first-customer fit | After the first connector (Salesforce/HubSpot/QuickBooks) is proven |

---

## 9. Non-Functional Requirements

- Every dollar figure surfaced to a user must be traceable to source data
  (contract clause + invoice line item) — no black-box numbers.
- All LLM calls must use structured output (JSON schema / function calling),
  not free-text parsing.
- Background jobs must be idempotent — a reconciliation run can be safely
  re-triggered without creating duplicate recovery cases.
- No customer-facing recovery case is created directly from a low-confidence
  extraction without human approval.

## 10. Explicit Non-Goals (out of scope for this product)

- Chat/Q&A interface over contracts.
- General-purpose document search or PDF chat.
- Replacing the CLM or ERP system — LedgerDrift reads from them, it doesn't
  replace them.
- Manual data entry as a primary workflow — ingestion must be file-upload or
  API-based, not human transcription.

## 11. Definition of Done for MVP Demo

The demo is successful when, using a real (or realistic sample) customer's
contract + invoice data:
1. A contract is uploaded and its terms are extracted with confidence scores.
2. At least one discrepancy between contract terms and billed invoices is
   correctly identified.
3. A recovery case is generated showing the exact dollar delta, the source
   clause, and the invoice line item(s).
4. A low-confidence extraction is correctly routed to human review instead of
   auto-generating a case.
5. The Finance-facing review console lets a user confirm, adjust, or dismiss
   the case.
