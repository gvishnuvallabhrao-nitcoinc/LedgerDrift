# Changelog

All notable changes to LedgerDrift, in the order they happened.

## 2026-07-08

### Fixed — `effective_date` was wrongly required for every term type

Reported bug: a flat price clause with no date anywhere in the contract
(e.g. "Section 1 - Pricing. $100 per seat") failed the `date_parses` sanity
check and had its confidence capped, even though the extraction itself was
correct.

- `app/services/extraction.py`: `effective_date` removed from the required
  fields in the LLM structured-output schema; added an optional
  `no_expiration` flag for discounts that explicitly don't expire. Prompt
  updated to tell the model not to invent a date when none exists. Added a
  `field_validator` normalizing a blank string to `None` (some providers
  return `""` instead of omitting an optional field).
- `app/services/confidence.py`: `date_parses` is now only *required* for
  `escalator` (always time-bound) and `discount` (unless `no_expiration`);
  a missing date on `price`/`entitlement` now passes automatically. A date
  that's present but unparseable still fails, regardless of term type.
- `app/models/contract_term.py` + migration `0003`: `effective_date` is now
  a nullable column; added `no_expiration`.
- **Also fixed the downstream bug the original report missed**:
  `app/services/reconciliation.py::_effective_on_or_before` previously
  treated a missing date as "never applies to any invoice" rather than
  "applies unconditionally" — so a dateless price term, once no longer
  penalized on confidence, would have silently matched zero invoices and
  produced zero recovery cases. Fixed to treat `None` as unconstrained.
  Verified live: a dateless $100/seat term billed at $80 now correctly
  produces a $20 recovery case (it produced none before this fix).

### Changed — confidence formula only hard-caps on checks that indicate a wrong dollar value

`combine_confidence` previously hard-capped the score to ≤50% whenever
*any* sanity check failed, including `date_parses` — meaning a single
false-required-date failure (see above) could crater an otherwise-correct
extraction to ~38%. Split checks into `CRITICAL_CHECKS` (value range,
sign, unit, percent-as-fraction — failures here mean the dollar value
itself might be wrong) and `CONTEXTUAL_CHECKS` (currently just
`date_parses` — failures here affect *when* a term applies, not whether
its value is right). Only critical failures hard-cap now; contextual-only
failures fall through to the normal weighted blend instead. Not a rewrite
of the formula (still rule-based, no ML) — a scoped correction to what
counts as a red flag.

### Added — `backend/scripts/reset_demo_data.py`

Test data (from live-testing extraction/reconciliation fixes throughout
this build) had accumulated directly under "Globex Corp" and a dozen
one-off "Test NN" customers, cluttering what should be a clean demo view.
Added a script to list customers with their data counts and reset a
customer's contracts/invoices/terms/cases (optionally deleting the
customer record too) by exact name or prefix. Used it to clean "Globex
Corp" back to zero and remove 12 throwaway test customers. Documented the
`Test`-prefix naming convention in `testing_docs/README.md` and the main
README.

### Added — Recoverable / Over-billed badge

`delta_amount = expected − billed` is intentional (positive = under-billed
= recoverable; negative = over-billed = customer owed a credit), not a
sign bug — confirmed and documented with an explicit comment in
`reconciliation.py` so it isn't "fixed" by mistake later. Finance
shouldn't have to infer this from a +/− sign alone: added a "Kind" column
on the Finance Review Queue table and a matching badge on the case detail
page, both driven by a shared `deltaKind()` helper in `frontend/src/api/types.ts`.

### Confirmed, not rebuilt — Confirm/Adjust/Dismiss actions

A separate review of the running app claimed these were missing from the
Finance Review Queue. They exist on the case detail page (behind "View
evidence") and were built and screenshotted two sessions ago;
`dismiss_reason` is already a proper enum, not free text. No code changes
needed — the review just hadn't clicked through to the detail page.

## 2026-07-07

### Added — Initial MVP build (SKILL.md, Phases 1–5)

**Backend** (Python / FastAPI / PostgreSQL / Redis / Celery)

- Data model (`app/models/`): `Organization`, `User`, `Customer`, `Contract`,
  `ContractTerm` (the entitlement graph), `Invoice`, `ReconciliationRun`,
  `RecoveryCase` — matching SKILL.md Section 6, with a `Customer` entity
  added since contracts/invoices both reference it but it wasn't explicitly
  modeled in the spec.
- Alembic migration `0001_initial` creating the full schema.
- JWT + OAuth2 password-flow auth (`app/core/security.py`,
  `app/api/routes/auth.py`), org-scoped multi-tenancy on every route.
- **Extraction + verification pipeline** (`app/services/extraction.py`,
  `confidence.py`, `pipeline.py`) — the core non-negotiable requirement:
  - LLM structured-output extraction (Anthropic tool-calling or OpenAI
    function-calling), never free-text/regex parsing.
  - A deterministic mock extractor used when no LLM key is configured, so
    the pipeline is fully testable/demoable offline.
  - Rules-based sanity checks (plausible value ranges, date parsing, unit
    recognition) combined with the model's self-reported confidence into
    one score.
  - Routing: high confidence → `auto_approved`; everything else →
    `pending_review`, blocking it from reconciliation until a human
    approves it.
  - Redis caching of parsed contract text so re-uploads don't re-call the
    LLM.
- **Reconciliation diff engine** (`app/services/reconciliation.py`):
  matches approved entitlements to invoice line items per customer,
  applies escalator/discount terms on top of a base price, and opens a
  `RecoveryCase` for every discrepancy — idempotent via a DB unique
  constraint on `(contract_term_id, invoice_id)`.
- **Leakage scoring** (`app/services/scoring.py`): scikit-learn
  `MinMaxScaler`-based ranking of recovery cases by dollar impact +
  confidence (documented as the swap-in point for a trained XGBoost
  regressor once labeled outcome data exists).
- **Connectors** (`app/services/connectors/`): a pluggable
  `InvoiceConnector` interface, a working CSV connector (the MVP's primary
  ingestion path), and a HubSpot connector (closed-won deals → invoice
  line items) as the one live Phase-5 connector.
- **Celery** (`app/workers/`): async contract processing on upload, an
  on-demand reconciliation task, and a daily-2am scheduled reconciliation
  sweep via Celery beat.
- Full REST API: customers, contracts (+ terms + review queue), invoices,
  reconciliation, recovery cases.
- `tests/`: unit tests for confidence scoring, the mock extractor,
  reconciliation matching/idempotency, and scoring — all runnable without a
  live DB/Redis/LLM.

**Frontend** (React + TypeScript + Vite)

- JWT auth context, typed API client.
- Pages: Ingestion (customer/contract/invoice upload + trigger
  reconciliation), Review Queue (approve/reject low-confidence terms with
  source clause shown), Recovery Cases (dollar-ranked queue), Case Detail
  (evidence + confirm/adjust/dismiss).

**Infra**

- `docker-compose.yml` (postgres, redis, backend, worker, beat, frontend),
  `.env.example`, `README.md`.

### Fixed — first live Docker run

- **Alembic migration bug**: `op.create_table()` tried to auto-create each
  Postgres ENUM type a second time after it was already explicitly created,
  raising `DuplicateObject`. Fixed by passing `create_type=False` on the six
  enum column definitions in the migration.
- **passlib/bcrypt incompatibility**: `passlib` 1.7.4 (unmaintained) crashed
  on every password hash/verify because its bcrypt backend self-test breaks
  under `bcrypt` 5.x's stricter 72-byte handling. Replaced `passlib` with
  direct `bcrypt.hashpw`/`bcrypt.checkpw` calls in `app/core/security.py`
  and dropped the dependency.
- Removed the obsolete `version:` key from `docker-compose.yml`.

*(Verified via the real API end-to-end: signup → customer → contract
upload → live extraction → review-queue approval → invoice upload →
reconciliation → recovery case with correct evidence and dollar delta;
confirmed idempotency by re-running reconciliation.)*

### Added — Landing/auth page redesign

- Replaced the plain login form with a full split hero/auth page
  (`frontend/src/pages/LoginPage.tsx`): animated aurora gradient
  background, staggered fade-in entrance, an animated 4-step flow diagram
  (Contract → LLM Extraction → Reconciliation → Recovery Case), and
  feature chips.
- Expanded into a full scrollable marketing page: "How it works" (4
  detailed steps), a stats band (1–3% ARR recovered, 100% traceable, 0
  duplicate cases — pulled from the actual product spec), a 6-card feature
  grid, a CTA section that scrolls back to the login form, and a footer.
- Gave the form panel its own soft branded gradient background instead of
  flat grey-white, after feedback that it looked like an unstyled leftover
  panel next to the dark hero.

### Fixed — landing page issues found while verifying

- The page was trapped inside the dashboard layout's `max-width: 960px`
  content wrapper, leaving dead grey space on wide screens. Fixed with a
  `main:has(.auth-shell)` full-bleed override.
- Vite's dev server wasn't picking up file changes through the Docker
  Desktop-on-Windows bind mount (native fs events don't propagate
  reliably). Enabled polling in `vite.config.ts`.

*(Verified via headless-browser screenshots at desktop and narrow
viewports, sign-up/login mode toggle, and the CTA scroll behavior — zero
console errors.)*

### Added — Cohere as a third LLM provider

- `app/services/extraction.py::_extract_with_cohere` — structured JSON
  output via Cohere's `v2/chat` `response_format` (json_schema), called
  directly over REST with `httpx` rather than the official `cohere` SDK,
  because that SDK hard-depends on `sagemaker`/`boto3`, which pins
  `numpy<2.0` and conflicted with `numpy==2.1.1` (required by
  pandas/scikit-learn here) — this broke the Docker build with
  `ResolutionImpossible` before the fix.
- `cohere_api_key` / `cohere_model` settings (default
  `command-r7b-12-2024`, Cohere's smallest/fastest model, free-trial-key
  friendly).
- Routing in `extract_contract_terms()` extended to check
  `LLM_PROVIDER=cohere`.
- `tests/test_extraction_routing.py` — provider-routing tests with the
  network call mocked out.

### Fixed — bugs found by testing Cohere against the live API

- **Percent-as-decimal-fraction bug**: Cohere returned `0.06` for "6%"
  instead of `6` (the mock extractor and the schema/reconciliation math
  both assume whole-number percentages — `reconciliation.py` divides by
  100). Had this term ever auto-approved, it would have silently computed
  a near-zero escalator. Fixed two ways:
  - Clarified the extraction schema + system prompt to explicitly require
    whole-number percentages.
  - Added a new rules-based sanity check, `percent_not_fraction`
    (`app/services/confidence.py`), that catches this regardless of what
    any given model returns — defense-in-depth rather than trusting the
    prompt alone.
- **Test-hygiene gap**: the mock-extractor tests silently depended on no
  real LLM key being present in the ambient environment/`.env` — they
  failed once a real Cohere key was configured for live verification. Made
  them hermetic by explicitly blanking provider keys via `monkeypatch`.
- Fixed a stray/inaccurate docstring in `connectors/base.py` referencing a
  `CONNECTOR_REGISTRY` that doesn't exist in the codebase.

*(Verified with a real, uncached call to `api.cohere.com/v2/chat`: correct
clause text, correct source location, and — after the fix — correctly
whole-number percentages, with both ambiguous-date terms correctly routed
to human review rather than a guessed date.)*

### Added — operational config

- Generated a cryptographically random `JWT_SECRET_KEY` (was a placeholder
  `change-me-to-a-long-random-string`), set in `.env`.

### Added — Rev 3 spec alignment (`Improved_Version.md`)

Read and diffed the revised spec (two-track architecture, two distinct
review gates) against the existing build; implemented the substantive gaps
rather than the purely cosmetic repo/API-naming suggestions:

- **`dismiss_reason` on recovery cases**: new `DismissReason` enum
  (`not_a_leak`, `immaterial_amount`, `customer_relationship`,
  `duplicate`, `other`) and `dismiss_reason` column
  (migration `0002_dismiss_reason`). The `/cases/{id}/action` endpoint now
  rejects a `dismiss` action without a reason code — this is the signal
  future leakage-scoring training will use.
- **Two review gates made explicit, not just structurally separate**:
  - Renamed the frontend nav/pages to match the spec's own vocabulary:
    "Verification queue" (Gate 1 — contract ops, "is this extraction
    probably correct?") and "Finance review queue" (Gate 2 — Finance, "is
    this worth pursuing?"), each with subtitle copy stating its purpose
    and owner.
  - Added matching docstrings in `pipeline.py`, `contracts.py`, and
    `cases.py` so the distinction survives in the code, not only the UI.
- **Two-track architecture invariant enforced, not just true by
  accident**: `tests/test_architecture_invariants.py` statically checks
  (via AST import inspection) that no invoice/CRM/reconciliation module
  ever imports the LLM extraction path. Documented in
  `connectors/base.py` and `pipeline.py`.
- Explicitly did **not** rename the API routes or reorganize
  `app/services/` into the spec's suggested `app/extraction/` /
  `app/connectors/` / `/entitlements/...` layout — that's naming churn
  with no behavior change over the existing organization.
- Explicitly did **not** implement "confirm triggers a draft invoice
  adjustment" (Section 5.1's narrative aside) — no connector in this
  codebase has ERP write access, and it isn't in the spec's concrete phase
  checklist. Documented as a future integration in the README instead of
  faking a stub.
- Frontend: dismiss-reason dropdown on the case detail page, reason label
  shown on both the case list and detail views.

*(Verified live: dismiss without a reason → `400`; dismiss with a reason →
stored and displayed correctly in the UI, screenshotted.)*

### Fixed — stale nav references after the Gate rename

- `UploadPage.tsx`: the post-reconciliation status message still said
  "Check the Recovery Cases tab shortly" after the tab had been renamed to
  "Finance Review Queue" — the tab it pointed to no longer existed.
- `ReviewQueuePage.tsx`: subtitle still referenced "the Recovery Cases
  queue" instead of "the Finance Review Queue".

*(Verified by driving the full flow through the real browser UI end to
end — new customer → contract upload → live extraction → approve in
Verification Queue → run reconciliation → new case correctly appears in
Finance Review Queue with the right dollar delta and confidence. The
underlying reconciliation logic was never broken; only the status text was
stale.)*
