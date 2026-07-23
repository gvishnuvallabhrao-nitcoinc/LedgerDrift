# Changelog

All notable changes to LedgerDrift, in the order they happened.

## 2026-07-23 (Xero token auto-refreshes — no more 30-minute 502)

### Added — the app keeps its own Xero token alive

The Xero access token lives 30 minutes, so "Sync from Xero" / "Discover Xero
contacts" kept failing with a 502 and needed a manual host-side
`refresh_xero_token.sh` + `--force-recreate` between uses (three times in one
day, which is what prompted this). The refresh logic now lives in the app.

- New `app/services/xero_auth.py` + `xero_tokens` table (migration `0010`).
  The rotating token set is stored in the DB, not `.env` — the backend
  container can't write `.env` back (it's passed via docker-compose
  `env_file:`, read once at start, not bind-mounted), and Xero rotates the
  refresh token on every use, so a refresh that couldn't persist the new one
  would work exactly once. `.env`'s `XERO_REFRESH_TOKEN` is now only a
  bootstrap seed for a fresh DB (and a recovery seed if the DB token dies).
- The Xero routes (`sync/xero`, `xero/contacts`) go through a `_call_xero`
  helper: it resolves a token via `get_valid_access_token` (refreshing
  proactively when within 2 min of expiry), and on a stray 401 —
  clock skew, or a token invalidated early upstream — force-refreshes once
  and retries. A 30-minute lapse no longer reaches the user at all.
- Auth failures still map to **502, never 401** — unchanged and deliberate: a
  401 from this API logs the user out of LedgerDrift itself (deps.py). Only a
  genuinely dead refresh token (>60 days, or used elsewhere) now produces the
  502, with a message pointing at the one-time browser re-auth.
- Recovery path preserved: if the DB refresh token is dead, `force_refresh`
  falls back to a *different* `.env` seed — so pasting a fresh token into
  `.env` after re-auth still recovers, with no manual DB surgery.

Verification:
- 83 backend tests pass (was 79). New hermetic `test_xero_auth.py` covers the
  refresh HTTP contract (success, `invalid_grant` → typed `XeroAuthError`,
  missing/empty tokens) via `httpx.MockTransport`.
- Live against real Xero + Postgres: empty DB → seeded from `.env` → refreshed
  → persisted; `GET /connections` with the DB-issued token returned **200**;
  the stored refresh token rotated away from the `.env` seed (persistence
  confirmed); a second call used the cache without re-rotating; and the
  dead-DB-token → `.env`-seed fallback was exercised with a mock transport.
- `xero_auth.py` added to the two-track import-boundary guard
  (`test_architecture_invariants.py`) — it's structured-track code and must
  never import the LLM path.

Note: the host-side `refresh_xero_token.sh` still works but is now for
bootstrap / recovery only, not routine expiry. `XERO_TOKEN_REFRESH.md` and
`.env.example` updated to match.

## 2026-07-16 (escalator no longer double-counts an explicit price schedule; "Recoverable" recoloured)

### Fixed — an escalator was applied on top of a price schedule that already contained it

Reported from a live case's evidence panel (Orion Solutions, 3-year contract,
billed annually). Invoice #2 (2025-04-01) cited the correct source clause —
*"Year 2 (Apr 2025 – Mar 2026): $21,000"* — and then added a further +5%,
rendering an expected amount of **$22,050** where the schedule itself says
**$21,000**. As the reporter put it: if the source clause is Year 2, the
expected amount should already *be* Year 2's figure.

Root cause: the contract states its escalation twice — once as an explicit
year-by-year billing table (Y1 $17,000 / Y2 $21,000 / Y3 $22,050, each
extracted as its own dated price term) and once as a standalone
*"Annual Escalation: 5%"* escalator term. Both matched the same invoice line,
and `apply_matched_terms` applied the escalator on top of the Year 2 price — a
figure that already had the 5% baked in. The existing
`_is_superseded_by_later_price` guard didn't catch it: it only suppresses an
adjustment when a price term is dated *strictly after* it, and here the Year 2
schedule entry and the escalation share an effective date (2025-04-01).

Fix: `_price_is_scheduled_successor()` — when the applied price is itself a
later entry in a schedule (some other matched price term is dated strictly
earlier), that figure already reflects escalation up to its own period, so
escalator terms are dropped entirely. The ordinary "derive future years from
the base rate" case (a single base price + escalator) is deliberately
untouched: the base has no strictly-earlier price to be a successor of, so
`test_expected_amount_applies_escalator_on_top_of_price` still passes
unchanged. Same principle as the guards around it — **a stated figure is
authoritative over a figure this engine can re-derive.**

- Regression test:
  `test_expected_amount_does_not_stack_escalator_on_an_explicit_price_schedule`
  — pins all three years and asserts no escalator step survives in the Year 2
  breakdown (suppressed, not merely reordered).
- 79 backend tests pass (was 78).
- Verified live: after re-running reconciliation, the Finance review queue
  shows Orion Solutions #1 2024-04-01 *no discrepancy*, **#2 2025-04-01
  expected $21,000 vs billed $19,500 → $1,500 recoverable**, #3 2026-04-01
  *no discrepancy* — matching the contract's own schedule on all three years.

Worth knowing for the next reconciliation fix: the corrected math only reaches
an existing case on the *next run*. An `open` case is recomputed when
reconciliation is re-triggered for that customer, so the queue kept showing the
stale $22,050 until a re-run — the code being right isn't the same as the queue
being right.

### Changed — "Recoverable" is now yellow, not green

The Kind badge reused the green `resolved` styling, so a case that still needs
chasing read as settled. `deltaKind()` (`frontend/src/api/types.ts`) now
returns dedicated `recoverable` / `overbilled` class names instead of
`positive` / `negative`, and both call sites (`CasesPage`, `CaseDetailPage`)
key off the class directly rather than a `kind.className === "positive"`
ternary.

- `.badge.recoverable` is a yellow pill (`#fef9c3` / `#854d0e`); the delta
  figure uses a new `--warning: #a15c07` token, since pure yellow text is
  unreadable on white. Over-billed stays red.
- No semantic change: **"Recoverable" still means delta > 0 = under-billed.**
  The `delta = expected − billed` sign convention is untouched. The rename is
  presentational only — prompted by the reporter reasonably asking whether
  "Recoverable" meant underbilled, which it does.
- `tsc --noEmit` clean. Not visually verified — a CSS-only change that no test
  exercises.

## 2026-07-10 (landing-page accuracy fixes + app-wide UI refresh)

Requested directly: the landing page's "How it works" / "Why LedgerDrift"
content had inaccuracies, and both the landing page and the post-login
pages needed a UI/UX pass.

**Copy accuracy (the substantive fixes):**
- The hero flow diagram showed Contract → Extraction → Reconciliation →
  Recovery Case — implying extraction feeds reconciliation directly, which
  contradicts the product's core two-gate rule ("do not merge the two
  review points", Improved_Version.md Section 1.1). Now six nodes with the
  two human gates visually distinct (amber, labeled "Gate 1 · contract
  ops" / "Gate 2 · confirm / dismiss").
- "How it works" went from 4 steps ending at case creation to 5 steps
  ending where the product actually ends: Gate 2, Finance deciding — and
  now mentions what's really built: Xero sync, unmatched-line surfacing,
  the cross-currency refusal, reason-coded dismissals, and the append-only
  audit trail.
- "Why LedgerDrift" cards refreshed to the current truth: calculation
  breakdowns, the two separate gates as their own card, the audit trail
  (including that adjustments preserve the AI's original figure), the
  "nothing slips silently" guarantees, and the ROI dashboard. Dropped the
  overlapping "No black-box numbers"/"Idempotent" cards by folding them
  into Evidence-backed and Continuous.

**UI refresh (styles.css, all pages at once):**
- Sticky translucent top nav with the brand logo mark and pill-style
  active/hover states.
- Design tokens (radius, layered shadows, soft primary tint), wider
  content column (960→1080px).
- Tables: uppercase muted headers on a tinted band, row hover, tabular
  numerals, rounded card treatment. Cards/KPI tiles: consistent radius +
  subtle shadow. Buttons: hover/focus-visible states, refined
  primary/danger. Inputs: focus rings.
- Verified every page live via Playwright at 1440px (landing hero + full
  scroll, Finance queue grouped view, Dashboard, Ingestion, Verification
  queue, Unmatched lines) — zero console errors, typecheck clean. No
  backend changes.

## 2026-07-10 (retiring a mistaken contract upload — and the orphaned-cases bug it exposed)

Nova Systems' first contract PDF was wrong; a corrected one was uploaded
alongside it. Reconciliation matches ALL of a customer's approved terms
with no concept of one contract superseding another, so both extractions
were active at once — and since the old one's per-year price rows carried
later effective dates, the mistaken contract was actually *winning* the
price-selection tie-breaks. Retiring it = rejecting all its terms (there
is no delete-contract feature; rejection is reversible and audit-logged).

- **Bug found doing that**: rejecting a term never cleaned up its
  still-open cases. The reconciliation loop only touches cases keyed by a
  currently-eligible term, so the retired contract's cases sat orphaned in
  the Finance Review Queue forever, frozen with stale evidence. Fixed in
  `run_reconciliation`: still-open (or machine-set `in_review`) cases
  whose `contract_term_id` is no longer eligible are deleted at the start
  of every run — resolved/dismissed cases stay untouched, as always. A
  manual match pointing at a deleted case keeps its link row (the
  line↔term pairing is still true training data) with the dead case
  reference detached.
- `review_contract_term` now fires reconciliation on **reject** too, not
  just approve — otherwise the orphan cleanup wouldn't happen until the
  next manual run or the daily beat sweep.
- **Extraction variance, worth knowing**: the corrected PDF contains a
  year-by-year billing table (Y1 $13,500 net, Y2 $15,750, Y3 $16,537.50),
  but its first extraction returned only the three headline terms
  ($15,000 price / 10% Y1 discount / 5% escalator) — with which the
  engine cannot know the Y1 discount ends (no later dated price to
  supersede it) and cannot compound the escalator, producing two false
  over-billed cases. Cleared the Redis extraction cache for that
  contract's text and re-ran extraction: the second pass captured the
  billing-table rows as dated price terms. Rejected the redundant
  overlap (duplicate $15,000 price; a $1,500-USD discount that
  double-encodes the kept 10% one; both escalator extractions — the
  escalation is already baked into the per-year rows, and one of the two
  was the known 0.05-fraction bug, correctly parked in review).
- End state verified live against the contract's own billing table:
  Nova's grouped Finance-queue block reads #1 2024 No discrepancy
  ($13,500 = $13,500), #2 2025 No discrepancy ($15,750 = $15,750),
  #3 2026 Over-billed −$962.50 ($16,537.50 expected vs $17,500 billed) —
  the one real leak, exactly. All orphaned/stale cases from the mistaken
  contract and the mixed interim runs were removed by the new cleanup.
  78/78 tests pass.

## 2026-07-10 (currency-mismatch guard — roadmap item 4, last of the batch)

Nothing stored what currency an invoice was denominated in, so a USD
contract term matched against an INR invoice computed a confident, wrong
delta (~83x off) with no warning. This pass is detection and refusal only —
deliberately NOT currency conversion.

- `invoices.currency` (migration `0009`). The backfill deliberately does
  NOT default to USD (the original plan) — a real INR customer (Google)
  already exists whose terms and invoices are both genuinely INR, and a
  USD backfill would have instantly flagged their correct data as
  mismatched. Instead: the invoice's own raw `CurrencyCode` when present
  (Xero payloads carry it), else the customer's configured currency.
  Verified post-migration: Google's invoice backfilled as INR, everything
  else USD. Going forward, Xero sync persists the real per-invoice
  `CurrencyCode`; CSV uploads inherit the customer's currency (a CSV has
  no currency column). Currency lives at the invoice level, not per-line —
  Xero has one CurrencyCode per invoice.
- `detect_currency_mismatch()` in `reconciliation.py`: flags when any
  matched *monetary* term (unit is a currency code, incl. `_per_unit`
  forms; percent/seat units have no denomination) differs from the
  invoice's currency. Reuses `confidence.py`'s `COMMON_CURRENCY_CODES` —
  one definition of "what counts as a currency" across both layers (legal
  under the two-track invariant: confidence is the rules layer, not the
  LLM path). An unknown/unrecognized invoice currency never claims a
  mismatch — that would be its own kind of confident wrong claim.
- On mismatch, both the automatic loop and the manual-match path refuse to
  compute: amounts zeroed, no breakdown, `evidence.currency_mismatch: true`
  + details (`{invoice_currency, term_currencies}`), and the case is
  routed to `in_review` — the manual-review state — instead of `open`. An
  existing still-`open` case is updated in place into the flagged state;
  once `in_review` it's a human's call and later runs leave it alone. A
  manual link across currencies still stores the link (training data) and
  says so in its response message.
- UI: an amber "⚠ Currency mismatch" badge (distinct from Recoverable /
  Over-billed) with "—" for delta/expected in both Finance-queue views,
  and a banner on the case detail page explaining what was refused and why,
  showing billed in the invoice's actual currency, with the two options
  spelled out (adjust with a converted amount, or dismiss).
- Found while verifying live: the first run showed NO flag — the Celery
  worker doesn't hot-reload like uvicorn does, so reconciliation was still
  executing pre-guard code. `docker compose restart worker beat`, re-ran,
  and the existing wrong case ($50 delta computed across EUR/USD) updated
  in place to the flagged, zeroed, in_review state. Worth remembering for
  any future change to reconciliation/tasks code.
- Tests: 8 new in `test_currency_guard.py` (USD-vs-INR flags; same
  currency and case-insensitivity don't; percent/seat units can't
  mismatch; `usd_per_unit` recognized; None/unknown invoice currency stays
  silent; one mismatched term among matching ones still flags; Xero
  normalization carries `CurrencyCode` through). 78/78 pass.
- Verified live end to end: a "Test Currency" customer (EUR) with a USD
  contract term produced the flagged in_review case with zeroed amounts;
  Google's INR/INR case re-reconciled unflagged; queue badge and detail
  banner screenshotted via Playwright (zero console errors). Test customer
  cleaned up.

## 2026-07-10 (Finance queue: grouped-by-customer view)

Requested directly, prompted by Nova Systems' three-year contract: its
three annual invoices produced rows scattered through the flat ranked
list, with the clean year invisible entirely — the desired reading is
"year 1 over-billed, year 2 clean, year 3 over-billed" in one place.

- `CasesPage.tsx`: new "By customer" view (default; the original
  dollar-ranked flat list is one toggle away). One block per customer,
  one row per invoice in date order (`#1 · 2024-01-01`, ...) — the
  invoice's case(s) with delta/status if any exist, or a "No discrepancy"
  marker if none do, so clean years are part of the story instead of
  absent from it. Customers are ordered by total absolute delta, keeping
  the dollar-ranked spirit.
- Honesty footnote (once, below the groups): "No discrepancy" means no
  case was opened — either the invoice matches the contract within a
  cent, or none of its lines matched any term at all; the Unmatched
  lines tab tells which. Claiming "no loss" outright would overstate
  what the matcher actually checked.
- Grouped view always loads all case statuses (a status filter would
  punch holes in the per-invoice story); the status filter row appears
  only in the ranked view. Frontend-only change — no backend touched.
- Verified live (Playwright, zero console errors): Nova Systems renders
  as one block — #1 2024-01-01 Over-billed −$1,000, #2 2025-01-01 No
  discrepancy, #3 2026-01-01 Over-billed −$962 — with Vertex/Acme/Google
  grouped the same way and the ranked list unchanged.

## 2026-07-09 (append-only audit trail — roadmap item 3)

Cases are accusations about money, but nothing recorded *who* approved a
term or dismissed a case, at what values, or when — and open cases are
deliberately updated in place by re-runs, which erases what a reviewer
actually saw. Third of the four scoped roadmap items.

- New `audit_log` table (migration `0008`): `actor_user_id`, `action`,
  `entity_type`, `entity_id`, `details` (jsonb), `created_at`. No FK on
  `entity_id` — it's polymorphic (terms / cases / manual matches) and an
  audit row must survive its entity being hard-deleted (e.g. by
  `reset_demo_data.py`, which deliberately does NOT touch this table).
  **Append-only by contract**: no update/delete route exists, and nothing
  in application code mutates rows.
- Rows are written on every gate decision, no exceptions: `term_approved` /
  `term_rejected` (Verification queue — details capture the confidence
  score the reviewer saw at time of action, plus any corrected value
  alongside the AI's original), `case_confirmed` / `case_adjusted` /
  `case_dismissed` (Finance review queue), and `manual_match_created`
  (Unmatched lines view, anchored to the resulting case when one opened).
- **Adjust captures both numbers**: `original_delta_amount` is read *before*
  the mutation overwrites `delta_amount` — after that line the AI's figure
  exists nowhere else. This is the detail that turns "we log actions" into
  "we can reconstruct exactly what a human overrode."
- `record_audit()` adds the row in the caller's transaction (an action that
  fails to commit must not leave a phantom audit row, and vice versa); the
  `*_details()` builders in `services/audit.py` are pure functions so the
  captured shape is unit-testable.
- `GET /cases/{id}/activity` — chronological trail for a case *and its
  underlying contract term* (the Gate-1 approval that let the term into
  reconciliation is part of the case's story; terms have no detail page of
  their own, so this is where their history is visible). Rendered as an
  "Activity" section on the case detail page with human-readable action
  labels and the one detail worth surfacing inline per action.
- Tests: 6 new in `test_audit.py` pinning the exact captured keys —
  especially that adjust records both original and adjusted deltas. 70/70
  pass.
- Verified live end to end with a "Test Audit" customer: approved a term
  (audit row shows confidence 1.0 at review time), adjusted its $50 case to
  $40 (row shows `original_delta_amount: 50.0, adjusted_delta_amount:
  40.0` — the case row itself now only knows 40), manually linked a
  second, unmatchable line ($80 case), dismissed it (`dismiss_reason:
  not_a_leak`), and the case detail Activity section rendered all three
  events chronologically with actor emails (Playwright, zero console
  errors). Test customer cleaned up afterward — audit rows survive the
  reset, as designed.

## 2026-07-09 (ROI dashboard — roadmap item 2)

The buyer is a CFO and the spec's whole premise is "a real dollar figure
from your own data" — but no aggregate view existed anywhere; every number
needed was already sitting in `recovery_cases`. Second of the four scoped
roadmap items.

- `GET /dashboard?customer_id=` (`api/routes/dashboard.py`) — org-wide when
  `customer_id` is omitted, one customer otherwise. Aggregation lives in
  `services/dashboard.py` as a pure function over already-loaded rows
  (unit-testable without a DB, like the rest of the suite). No new tables.
- Definitions, deliberately: **identified** = all non-dismissed cases,
  split into recoverable (positive delta) vs. over-billed (negative) —
  dismissed cases are excluded from the headline (a human judged them not
  real; counting them would inflate ROI with known non-leaks) but reported
  as their own tile (matcher-precision context). **Pending** = open +
  in_review; **recovered** = resolved. The **trend** (per month, from case
  `created_at`) includes dismissed cases — it answers "how much was
  flagged over time", and rewriting history as decisions change would be
  worse than the mismatch.
- Amounts are grouped per currency and never summed across currencies
  (same convention as the Finance Review Queue's total line) — an
  org-wide INR+USD blend would be a meaningless number. Multiple
  currencies render as separate KPI/chart sections.
- New "Dashboard" page (`DashboardPage.tsx`, first nav item): customer
  selector defaulting to "All customers", five KPI tiles (leakage
  identified / over-billed / recovered / pending / dismissed), and a
  monthly diverging column chart — recoverable above the baseline in blue,
  over-billed below in red (polarity encoding, not two arbitrary series
  colors). Hand-rolled SVG, no charting library added (none existed in
  package.json). The blue/red pair was validated with a palette checker
  against the app's white card surface (CVD ΔE 74.6, contrast ≥3:1), and
  the chart ships a legend, full-band hover tooltips, and a table view of
  the same numbers below it so no value is gated behind hover.
- Found while verifying the first render: the landing page's dark-hero
  stats band already owned `.stat-tile`/`.stat-value`/`.stat-label` (white
  gradient text-fill) — the dashboard tiles rendered near-invisible.
  Renamed the dashboard's classes to `kpi-*` rather than touching the
  landing page's.
- Tests: 7 new in `test_dashboard.py` (recoverable/over-billed split;
  dismissed excluded from identified but reported; pending vs. resolved
  buckets; currencies never summed together; month ordering; dismissed
  kept in trend; empty state). 64/64 pass.
- Verified live (Playwright, zero console errors): all-customers view
  shows the real current state ($2,650 identified across 2 open cases —
  Vertex Dynamics $2,400 + Acme Technologies $250), per-customer view
  scopes correctly (Vertex alone: $2,400, 1 case), hover tooltip shows
  month/recoverable/over-billed/count.

## 2026-07-09 (Unmatched invoice lines view + manual term linking — roadmap item 1)

The automatic matcher is keyword/word-overlap based; an invoice line sharing
no vocabulary with any contract term silently never produces a case — the
worst failure mode for a product whose pitch is "we find what you missed",
because nothing anywhere surfaced the false negative. First of four scoped
roadmap items (unmatched view, ROI dashboard, audit trail, currency guard).

- New "Unmatched lines" page (`UnmatchedLinesPage.tsx`, nav between the two
  queues): per customer, every invoice line the matcher links to zero
  approved terms, with a dropdown to manually link a line to one of that
  customer's approved terms.
- `GET /reconciliation/unmatched-lines?customer_id=` — computed on the fly
  via the existing `_matches()` logic against the *current* entitlement
  graph, not persisted per run (approving a new term immediately drops its
  now-matching lines from the list; runs don't store per-line results and
  don't need to start).
- `POST /reconciliation/manual-match` — always records the link in the new
  `manual_matches` table (migration `0007`): invoice id + line index + a
  **full snapshot of the line-item dict** (line items are anonymous JSONB
  entries with no ids of their own — the snapshot makes each row a
  self-contained labeled training example for a future, better matcher),
  plus `linked_by`/`created_at` and the resulting case id. Then opens a
  recovery case through the same arithmetic as an automatic match —
  `apply_matched_terms()`, split out of `_expected_amount_for_line_item()`
  so a forced link computes expected/breakdown identically — when the
  linked term reveals a discrepancy; a zero-delta link is kept as training
  data with no case, same threshold as the automatic path.
- `recovery_cases.match_source` (`auto` | `manual`, same migration):
  manually-established cases are never mistaken for automatic matcher
  output — shown as a "manual match" note in the Finance Review Queue's
  Kind column.
- A manual link colliding with the `(contract_term_id, invoice_id)`
  uniqueness (an auto case already exists for that pair) returns a clear
  409 pointing at the existing case, rather than silently overwriting a
  case that may already carry a human decision. Duplicate links also 409.
- `GET /contracts/terms/approved?customer_id=` — the link-target list;
  declared before `/terms/{term_id}` for the same route-ordering reason
  documented there (verified `/terms/pending-review` still returns 200).
- `scripts/reset_demo_data.py` now deletes `manual_matches` first — its
  FKs to invoices/terms/cases would otherwise break every reset.
- Fixed during live verification: `current_user.id` → `current_user.user_id`
  (`CurrentUser` is the lightweight auth context, not the User model) —
  first manual-match POST 500'd on exactly this.
- Tests: 7 new in `test_unmatched_lines.py` (no-vocabulary-overlap lines
  are reported; matched and already-linked lines are excluded; a forced
  link computes the same expected/breakdown an automatic match would,
  including quantity and the no-price-term fallback). 57/57 pass.
- Verified live end to end, API and browser (Playwright): a "Test
  Unmatched" customer with a real extracted $200/seat term and a
  "Quarterly Data Retainer" invoice line (zero vocabulary overlap —
  unmatchable by design) showed up in the view, linked via the UI, opened
  a correct $200 expected / $120 billed / $80 delta case marked "manual
  match" in the Finance Review Queue, disappeared from the unmatched list,
  and 409'd on a repeat link. The view also immediately surfaced a real
  finding in existing data: Google's genuine ₹8,000 "Enterprise AI
  License" Xero invoice line is unmatched (that customer has no approved
  terms at all). Test customer cleaned up via `reset_demo_data.py`.

## 2026-07-09 ("Sync from Xero" reported "TypeError: Failed to fetch")

Clicking "Sync from Xero" on the Ingestion page threw a raw
`TypeError: Failed to fetch` in the browser with no useful message. Reproduced
live with Playwright: the browser console actually showed a CORS error
(`No 'Access-Control-Allow-Origin' header is present`), which is misleading —
`docker compose logs backend` showed the real cause was an unhandled
`httpx.HTTPStatusError` (Xero returned 401, access tokens only last 30
minutes). FastAPI's default 500 response for an unhandled exception has no
CORS headers, so the browser reports it as a CORS/network failure instead of
a normal HTTP error, hiding the actual, fixable cause.

- `api/routes/invoices.py`'s `sync_xero_invoices()`: now catches
  `httpx.HTTPStatusError` and `httpx.RequestError` around
  `XeroConnector().fetch_invoices()` and turns them into a proper
  `HTTPException` with an actionable message, instead of letting them
  propagate unhandled.
- Deliberately returns **502 Bad Gateway**, not 401, for an expired/invalid
  Xero token. First attempt used 401, but the frontend's `client.ts` already
  treats any 401 outside `/auth/` as "your LedgerDrift session expired" and
  auto-logs the user out (added earlier for stale-JWT handling) — reusing
  401 here would have logged the user out of the whole app over an unrelated
  third-party token expiry. Caught this before shipping it by re-running the
  Playwright repro after the first fix and seeing the status message get
  wiped by the logout redirect. 502 correctly signals "an upstream service
  failed" without touching the LedgerDrift session.
- Verified live (Playwright): clicking "Sync from Xero" with an expired
  token now shows `Error: 502 Bad Gateway: {"detail":"Xero access token
  expired or invalid — get a fresh one and update XERO_ACCESS_TOKEN..."}` on
  the Ingestion page, stays on `/upload`, and does not redirect to `/login`.

## 2026-07-10 (multi-year price schedules: a one-time discount applied forever)

Reported directly, from a real 3-year contract (Nova Systems): a "Year 1
Discount" (10%, stated alongside a full year-by-year billing table showing
each year's already-computed total) was getting reapplied to Year 2 and
Year 3 too — all three years computed the identical wrong expected amount.
User's instinct ("I think dates are the main issue") was exactly right.

Root cause: the contract term schema has no concept of a discount/escalator
*expiring* — only `effective_date` (a start), never an end. A term with no
end-date concept, once eligible, stays eligible for every invoice from
that date onward forever. That's correct for a genuinely permanent
escalator, but wrong for a discount explicitly scoped to "Year 1" only.
Compounding this: multiple `price`-type terms matched the same invoice
(a gross "Annual Subscription Fee" *and* a separately-extracted, already-net
"Year 1 Discount" row both dated the same day) with the previous
`price_terms[0]` picking whichever came first in an arbitrary DB order —
functionally random.

- `reconciliation.py`: added `_latest_price_term()` — among several matched
  price/entitlement terms, picks the one with the most recent
  `effective_date` (later price-schedule entries supersede earlier ones),
  falling back to the higher value on an exact-date tie (the more likely
  "gross" figure to apply a discount to, vs. an already-net one that would
  double-count).
- Added `_is_superseded_by_later_price()` — a discount/escalator only
  applies up until a *newer, explicitly dated* price term takes over.
  Derives an implicit "end date" from the next price term in the schedule,
  without needing a schema change.
- **Found a second, related bug while verifying live**: once the above
  correctly determined Year 2 no longer had a real discrepancy (delta
  rounds to $0), `run_reconciliation`'s existing early-`continue` for
  insignificant deltas skipped the invoice entirely — including a
  previously-created *stale* open case for it, which kept showing a
  phantom $3,250 "leak" that no longer existed post-fix. Fixed: that branch
  now deletes a still-`open` case for the same term/invoice pair when the
  freshly recomputed delta is no longer significant. Resolved/dismissed
  cases are still never touched (same reasoning as the earlier
  stale-case-update fix — a human decision already made must not be
  silently reversed).
- Added `test_expected_amount_bounds_a_one_time_discount_to_before_the_next_price_term`.
- **Also found, while digging into this live**: the Nova Systems contract's
  own PDF is internally inconsistent — it states "Year 1 Discount: -$2,500
  (10%)" on a $15,000 base, but 10% of $15,000 is $1,500, not $2,500; the
  contract's own "Total Cost" column for Year 1 ($13,500.00) is only
  consistent with the $1,500 reading. This is a data-quality problem in
  the source document itself, not a LedgerDrift bug — the regression test
  uses a corrected $1,500 to isolate and verify the actual algorithm fix.
  The live Year 1 case still shows a $1,000 delta because it's correctly
  computing "gross minus the contract's own stated (self-contradictory)
  discount dollar figure" — arguably a legitimate thing to flag for a human
  to go check with Nova Systems' vendor, not something reconciliation
  should paper over by guessing which of the contract's own conflicting
  numbers is "right."
- Verified live end-to-end: re-ran reconciliation for Nova Systems (a real
  3-invoice, 3-year customer) — Year 2 dropped to zero discrepancy (its
  stale $3,250 case deleted), Year 3 corrected to a real $962 discrepancy
  (contract's own escalation table says $16,538, actual invoice billed
  $17,500), Year 1 unchanged at $1,000 for the documented data-quality
  reason above.
- Note: also caught mid-fix that the Celery **worker** container doesn't
  auto-reload code on file change the way the FastAPI dev server does —
  `docker compose up -d --build` alone left a stale worker process running
  old reconciliation logic even after the backend server had the fix.
  `docker compose up -d --force-recreate backend worker` is required to
  actually restart the worker process.

## 2026-07-09 (Ingestion page silently defaulted to Globex Corp on every refresh)

Reported directly: refreshing the Ingestion page kept showing "Globex Corp"
selected instead of the "Select a customer" placeholder. Root cause:
`refresh()` auto-selected `customers[0]` whenever `selectedCustomerId` was
empty — true on every page load, since React state resets on refresh —
and `customers[0]` is whichever customer was created first (Globex Corp,
the oldest). This silently picked a customer for you with no visual cue,
easy to miss and work against the wrong customer by accident.

- `UploadPage.tsx`: removed the auto-select-first-customer line from
  `refresh()`. The page already handles no-customer-selected gracefully
  (existing "Select or create a customer above to enable uploads"
  messaging on every gated section), so there was no functional need for
  an implicit default — explicit selection is safer here than a silent
  guess.
- Verified live via Playwright: dropdown shows "Select a customer" on both
  first load and after a real page reload.

## 2026-07-09 (case-detail calculation breakdown + Customer column + duplicate-contract fix)

Follow-on to the discount bugs above — asked for "a better explanation"
matching a manual breakdown the user had written by hand (base price,
discount, expected, billed, leakage), and separately, for a company-name
column on the Finance Review Queue table so cases aren't anonymous.

- `reconciliation.py`'s `_expected_amount_for_line_item()` now returns a
  third value: an ordered, step-by-step breakdown (term id, label, the
  amount applied at each step, and the running total) of exactly how
  `expected_amount` was derived — stored on the case's
  `evidence.calculation_breakdown`. This is the actual arithmetic the
  backend performed, not a frontend re-derivation.
- **Found a fourth bug while wiring this up**: the same `Vertex Dynamics
  Contract.pdf` had been uploaded twice for that customer (once at 16:03,
  again at 16:15), producing two identical "Year 1 Discount (20%)" terms.
  Both matched the same invoice line and both got applied — the discount
  was silently doubled ($18,000 → $10,800 instead of $14,400). Added
  `_dedupe_identical_clauses()`: collapses terms that are exact duplicates
  (same type/value/unit/date/source text) before applying them, keeping
  the first. Deliberately narrow — two *different* discounts that happen
  to share a value are not deduped, only literal repeats.
- **Found a fifth bug in the same pass**: `Decimal` values from the DB
  formatted with Python's `:g` spec don't strip trailing zeros the way
  `float` does — `f"{disc.value:g}"` on a `Decimal("3600.0000")` column
  printed literally "3600.0000", not "3600". Fixed by casting to `float`
  before formatting in both the escalator and discount breakdown labels.
- `CaseDetailPage.tsx`: added a "How this was calculated" table rendering
  `calculation_breakdown` in the Delta card — each step's label and amount,
  running total, then Expected/Actual/Recoverable — matching the format the
  user wrote out by hand almost exactly. Falls back to the existing plain
  "Expected vs. billed" line for older cases created before this field
  existed.
- `CasesPage.tsx`: added a "Customer" column to the Finance Review Queue
  table (name resolved from the already-loaded customers list, no extra
  API call).
- Added `test_expected_amount_does_not_double_count_a_duplicated_contract_upload`.
- Verified live: re-ran reconciliation for both Vertex Dynamics and Acme
  Technologies. Vertex Dynamics' case corrected from the doubled $10,800 to
  the true $14,400 expected ($2,400 recoverable), with a clean breakdown
  ("Annual Subscription Fee $18,000 → Year 1 Discount -3600 USD → $14,400").
  Acme Technologies' long-standing case — untouched since the very first
  reconciliation run early in this project, well before any of today's
  fixes — turned out to have the *exact same* currency-discount bug
  (expected was -$1,050, a nonsense negative number); re-running corrected
  it to the true $850 expected / $250 recoverable, with a breakdown showing
  $1,000 price → +5% escalator → $1,050 → -$200 discount → $850. Both cases
  now sit correctly in the Finance Review Queue with the Customer column
  showing "Vertex Dynamics" and "Acme Technologies" respectively.

## 2026-07-09 (dollar-denominated discounts computed a wildly wrong leak — three linked bugs)

Asked to verify a manual calculation for a real uploaded contract (Vertex
Dynamics: $18,000 annual fee, "Year 1 Discount (20%)" shown in the contract
as "-$3,600.00", $12,000 actually billed → expected $2,400 in leakage).
The math was right, but the system would not have reproduced it — found
three real, linked bugs while checking:

1. **`confidence.py`**: `PLAUSIBLE_RANGES["discount"]` was hardcoded to
   (0, 100), i.e. always treated as a percentage. The LLM extracted this
   discount as `value=3600, unit="usd"` — a valid choice per
   `extraction.py`'s schema (a discount can legitimately be percent- or
   currency-denominated; tabular contracts commonly state the dollar figure
   directly). `value_in_plausible_range` failed (3600 isn't a plausible
   *percent*), hard-capping confidence to 37.5% and forcing pending_review
   on a completely correct extraction. Fixed: the plausible range for a
   discount now depends on whether its unit is percent- or
   currency-shaped (`DISCOUNT_PERCENT_RANGE` vs `DISCOUNT_CURRENCY_RANGE`).
2. **`reconciliation.py`**: `_expected_amount_for_line_item()`'s discount
   loop always did `base *= 1 - (value / 100)`, i.e. always treated `value`
   as a percentage regardless of `unit`. For this term that computes
   `18000 * (1 - 3600/100) = 18000 * -35`, a large nonsensical negative
   number, instead of `18000 - 3600 = 14400`. Fixed: now branches on
   `unit` — percent multiplies, currency subtracts directly.
3. **`reconciliation.py`**'s `run_reconciliation()`: a case for this
   term/invoice pair had already been created *before* the discount term
   was approved (so the discount wasn't yet eligible, wasn't applied, and
   the case showed `expected=$18,000` — wrong even before bug #2, since
   the discount just wasn't in the picture yet). Approving the discount
   afterward triggered a fresh reconciliation run, but the idempotency
   guard (`contract_term_id`+`invoice_id` uniqueness — intentional, stops
   duplicate cases) silently left the existing case untouched instead of
   correcting it, since it only checked for existence, never compared
   against freshly computed values. Fixed: an existing case is now updated
   in place with freshly computed amounts/evidence *only* while it's still
   `open` — `resolved`/`dismissed` cases are deliberately left alone, since
   a human already made a business call on those and silently rewriting
   the numbers under a completed decision would undermine trust more than
   a stale figure would.
- Added regression tests: `test_currency_denominated_discount_is_plausible`,
  `test_percent_denominated_discount_still_bounded_to_100`,
  `test_expected_amount_applies_percent_discount_multiplicatively`,
  `test_expected_amount_applies_currency_discount_subtractively`. Bug #3
  (the DB-touching `run_reconciliation` orchestration) has no unit test —
  consistent with the rest of this file, which has never had DB-backed test
  coverage — verified live instead.
- Verified live end-to-end: approved the discount term, re-ran
  reconciliation, and watched the existing (previously stale, $18,000/$6,000
  wrong) case update in place to the correct
  `expected=$14,400, billed=$12,000, delta=$2,400`, with the discount term
  now present in `matched_term_ids` — matching the manual calculation
  exactly.

## 2026-07-09 (moved Discover Xero contacts to the Customer section)

Placed in "3. Invoice upload" originally since it grew out of the "Sync
from Xero" flow, but pointed out directly: it's about creating customers,
not invoices — belongs in "1. Customer" instead.

- `UploadPage.tsx`: moved the whole "Discover Xero contacts" block (button,
  explanatory text, contact list, "Create customer" buttons) from section 3
  to section 1, right after the existing customer create form. Section 3 is
  back to being purely about invoices (file upload + Sync from Xero).
- Verified live via Playwright screenshot: panel renders correctly under
  "1. Customer", listing Google/Acme Technologies/Vertex Dynamics all with
  "this customer is found from Xero" badges.

## 2026-07-09 ("Xero" tag on the customer dropdown)

Requested directly: a small "Xero" tag next to Acme/Google in the customer
selector. Native `<select><option>` elements can't hold styled badges —
only plain text — so this is `· Xero` appended to the label, not a colored
pill like the one on the Discover-Xero-contacts panel; a real visual badge
would mean replacing the native dropdown with a custom-built one, out of
scope for what was asked.

- `UploadPage.tsx`: computes which customer IDs have at least one
  `source_system === "xero"` invoice from the already-loaded `invoices`
  list (no extra API call) and appends `· Xero` to those customers' option
  labels.
- Verified live: found "Google" didn't show the tag yet — creating a
  customer from the Xero-discovery panel doesn't auto-sync its invoices,
  that's still a separate step. Synced it (`POST /invoices/sync/xero` for
  Google), confirmed its real $8,000 "Enterprise AI License" invoice landed
  correctly this time (contrast with the earlier bug where it had been
  misattributed to other customers), and the dropdown then correctly showed
  "Acme Technologies (USD) · Xero" and "Google (INR) · Xero", with "Globex
  Corp (USD)" untagged since it has no Xero data.

## 2026-07-09 (one-click dev login)

Requested directly: retyping demo@acme.com/password123 on every reload
during active development was pure friction with no value.

- `LoginPage.tsx`: added a "Dev quick login" button that logs in with the
  seeded demo account in one click. Gated behind `import.meta.env.DEV`
  (Vite strips this at build time), so it's a no-op — doesn't even render —
  in a production build; never a real auth bypass shipped to users.
- Verified live via Playwright: one click lands on `/cases`, no typing.

## 2026-07-09 (discover Xero contacts instead of guessing customer names)

Suggested directly, after the earlier Xero misattribution fix: "in reality
in xero is google, arcn... make it proper filter like how many customer are
there in xero so it should be visible all not one and make small box like
this customer is found from xero." The underlying problem: the Xero
connector is a manual, name-matching integration (see `xero_connector.py`'s
class docstring) — a LedgerDrift customer must already exist with a name
that exactly matches a Xero contact before anything from that contact is
reachable at all. There was no way to see "Google" has real invoices in
Xero unless you already knew to go create a customer named exactly that.

- `xero_connector.py`: added `list_invoiced_contacts()` — groups Xero's
  `/Invoices` list by `Contact.Name`, returning invoice count + total per
  contact. Deliberately only calls the summary list endpoint, not the
  per-invoice detail endpoint `fetch_invoices()` needs — confirmed live that
  `Contact.Name`/`ContactID`/`Total`/`CurrencyCode` are already present on
  each list-endpoint entry, so no per-invoice detail fetch is needed just to
  discover who's out there.
- `invoices.py`: added `GET /invoices/xero/contacts` — calls the above, then
  cross-references each contact's name against the caller's org's existing
  customers and returns `matched_customer_id` (null if none exists yet).
- `UploadPage.tsx`: added a "Discover Xero contacts" button on the
  Ingestion page. Each contact shows its name, invoice count, and total;
  contacts with a matching customer get a "this customer is found from
  Xero" badge (the literal small box requested), and unmatched ones get a
  "Create customer" button that calls the existing `createCustomer()` with
  the contact's name and currency pre-filled from Xero.
- Added `test_list_invoiced_contacts_groups_by_contact_without_detail_fetch`
  — also asserts only one HTTP call happens, guarding against a future
  change accidentally adding N detail fetches to what's meant to be a cheap
  discovery view.
- Verified live end-to-end via Playwright: clicked "Discover Xero
  contacts" and saw "Google — 1 invoice(s), ₹8,000.00 [Create customer]"
  and "Acme Technologies — 1 invoice(s), $600.00 [this customer is found
  from Xero]"; clicked "Create customer" on Google and it correctly became
  a real customer with the found-from-Xero badge — this is real data, not
  test cleanup, since it's the actual customer being discovered.

## 2026-07-09 (view original invoice — CSV file or raw Xero data)

Follow-on to the contract file viewer: "in contract i can see pdf but what
about invoice if i want to see invoice original." Two different answers
depending on source:

- CSV-uploaded invoices: the file was parsed in memory and discarded —
  never persisted, unlike contracts. Added `invoices.source_file` (migration
  `0006_invoice_source_file.py`, nullable — Xero-synced invoices don't have
  one) and `upload_invoices_csv()` now calls `storage.save_upload()` before
  parsing, same as contracts already do. All invoices grouped from one CSV
  upload (by `invoice_date`) share that file reference.
- Xero-synced invoices: no uploaded file exists, but the full raw API
  response was already sitting in `raw_payload`, just never surfaced.
- `InvoiceOut` now includes `raw_payload` and `source_file`. Added
  `GET /invoices/{invoice_id}` (single-invoice detail — didn't exist before,
  only the org-wide list did) and `GET /invoices/{invoice_id}/file` (mirrors
  the contract file route; 404s with a clear message for Xero-synced
  invoices, which have no file to serve).
- `CaseDetailPage.tsx`: added a button under invoice line items that does
  the right thing per source — `source_file` set → fetches and opens the
  real CSV; Xero-synced → formats `raw_payload` as pretty-printed JSON
  client-side (no API call needed, it's already in the response) and opens
  that instead.
- Verified live: uploaded a fresh CSV, confirmed `source_file` was set and
  `GET .../file` returned the exact original bytes with the recovered
  filename (`04_discount_overbilled.csv`, not a raw UUID) and
  `Content-Type: text/csv`; confirmed the existing Acme Xero invoice's
  `raw_payload` came back with the full Xero response and its
  `GET .../file` correctly 404s. Cleaned up the test customer/invoice
  afterward via `reset_demo_data.py`.

## 2026-07-09 (approving a term never actually surfaced a case)

Reported directly: "after i gave approve and reject from verification queue
and in finance page i cant see history." Checked the data — a term had
genuinely been approved, but zero reconciliation runs had ever fired for
that customer. Root cause: approving/auto-approving a term only ever made
it *eligible* for reconciliation — nothing in the pipeline reacted to that
event. Reconciliation only ran when someone manually clicked "Run
reconciliation" on the Ingestion page, or once a day via the Celery beat
schedule. Worse, most terms don't even pass through the Verification Queue
at all — they're high-confidence and land as `auto_approved` straight out
of extraction — so this gap affected the common path, not just the
manual-review one.

- `contracts.py`'s `review_contract_term()`: on `approve`, now fires
  `run_reconciliation_for_customer.delay(...)` for that term's customer
  right away, instead of leaving it to the next beat sweep.
- `tasks.py`'s `process_contract()`: now fires the same task right after
  extraction finishes, covering the more common `auto_approved` path where
  no human ever visits the Verification Queue at all.
- Both are safe to fire liberally: `run_reconciliation` is idempotent (the
  unique constraint on `contract_term_id`+`invoice_id` in `recovery_cases`
  prevents duplicate cases), so re-triggering on every approval/extraction
  — even with no invoices yet, even if a run is already in flight — can't
  produce bad data, just a few extra no-op runs.
- `ReviewQueuePage.tsx`: approve/reject previously gave zero feedback — the
  term just silently vanished from the list. Added the same
  actionMessage/actionError + disabled-while-submitting pattern already
  used on the case detail page, and the approve message now explicitly says
  reconciliation is running.
- Verified live end-to-end with a fresh customer + the `03_price_and_discount.txt`
  / `04_discount_overbilled.csv` test fixtures: uploaded both, waited, and a
  case appeared (`-$45` delta, matching the fixture's documented "overbilled
  by the unapplied discount" expectation) — **without ever calling
  `POST /reconciliation/run` manually**. Cleaned up the test customer
  afterward via `reset_demo_data.py`.

## 2026-07-09 (view original contract from a recovery case)

The case detail page only ever showed the extracted clause as a quoted
string — no way to check it against the actual uploaded document, so a
reviewer had to trust the AI's quote on faith. Requested directly: "showing
all evidence instead of claiming in text only."

- `contracts.py`: added `GET /contracts/{contract_id}/file` — streams the
  original uploaded file back (`storage.read_upload()` already existed but
  was never wired to a route), recovering the human-readable filename from
  the `<uuid>_<original name>` stored form and setting
  `Content-Disposition: inline` so a PDF opens in the browser's native
  viewer rather than downloading.
- `contracts.py`: added `GET /contracts/terms/{term_id}` to resolve a
  `contract_term_id` (which is all `RecoveryCaseOut` carries) to its parent
  `contract_id`. Deliberately declared *after* the existing
  `/terms/pending-review` route — FastAPI/Starlette tries routes in
  declaration order and only moves to the next one when a path param's type
  coercion fails, so a `{term_id}` route declared first would intercept
  `/terms/pending-review`, fail to parse "pending-review" as a UUID, and
  return 422. Verified live that `/terms/pending-review` still returns 200
  after adding the new route.
- `CaseDetailPage.tsx`: added a "View original contract" button under the
  source clause. Resolves `contract_term_id` → `contract_id` → fetches the
  file as a `Blob` (needs its own fetch, not the shared `request<T>()`
  helper, since that assumes a JSON body) → opens it via
  `URL.createObjectURL` in a new tab.
- Verified live via curl (no case existed to click through — every current
  contract term is still sitting in Gate-1 pending-review, so no case has
  been created yet, which is correct given the two-gate model, not a bug):
  `GET /contracts/terms/{id}` correctly resolves to its `contract_id`, and
  `GET /contracts/{id}/file` returns the real PDF (`Content-Type:
  application/pdf`, recovered filename
  `Acme_Technologies_Contract.pdf`, not a raw UUID).

## 2026-07-09 (Xero sync imported invoices under the wrong customer)

Found live, from a direct question — "why does Acme show 2 invoices, one is
actually Google's": `XeroConnector.fetch_invoices()` had no filter on Xero's
`Invoices` query beyond `Type=="ACCREC"`, so it returned **every** invoice
in the whole Xero org regardless of who it was actually billed to. The
`sync_xero_invoices` route then persisted all of them under whichever
LedgerDrift `customer_id` happened to be selected at sync time. Checked the
actual data: of 4 synced invoice rows across two customers, only 1 was
correctly attributed — an $8,000 invoice really billed to Xero contact
"Google" had been imported under both "Globex Corp" and "Acme Technologies".
This directly corrupts reconciliation: it would match a completely
unrelated customer's contract terms against Google's invoice data and
produce meaningless leak/no-leak cases.

- `xero_connector.py`'s `fetch_invoices()`: now takes a `contact_name`
  argument and adds `AND Contact.Name=="<name>"` to Xero's server-side
  `where` filter, so the API itself only ever returns invoices billed to
  that exact contact (with `"` escaped for names containing quotes).
- `invoices.py`'s `sync_xero_invoices()`: looks up the target `Customer`
  (404s if it doesn't belong to the caller's org) and passes `customer.name`
  as `contact_name` — this is a string match against Xero's Contact.Name,
  so it depends on the LedgerDrift customer name matching the Xero contact
  name exactly (same manual-mapping tradeoff the whole connector already
  has, being a hand-configured single-tenant integration, not a full
  per-customer OAuth app).
- Added regression tests: `test_fetch_invoices_filters_by_contact_name`,
  `test_fetch_invoices_escapes_quotes_in_contact_name`.
- Cleaned up: deleted all 4 pre-fix invoice rows (none were reliably
  trustworthy — even the one that looked correct was only accidentally so)
  and re-synced both customers live. Result: Globex Corp → 0 invoices (no
  matching Xero contact — correct), Acme Technologies → 1 invoice, the real
  $600 one. The $8,000 Google invoice no longer appears under either.

## 2026-07-09 (Xero token refresh — self-service instead of redoing OAuth)

Refreshing an expired `XERO_ACCESS_TOKEN` required redoing the full manual
Postman OAuth2 authorization-code flow each time (30-minute access token
lifetime made this a recurring, painful chore). Xero's refresh_token grant
is much simpler, but needs `client_id`/`client_secret`/`refresh_token`,
none of which were persisted anywhere — only shown once in chat during the
original setup.

- `.env`: added `XERO_CLIENT_ID`, `XERO_CLIENT_SECRET`, `XERO_REFRESH_TOKEN`
  (gitignored, same as the other Xero secrets).
- Added `backend/scripts/refresh_xero_token.sh`: calls Xero's
  `refresh_token` grant and rewrites `.env` in place with the new
  `XERO_ACCESS_TOKEN` *and* the newly-rotated `XERO_REFRESH_TOKEN` — Xero
  invalidates the refresh token on every use (single-use, rotating), hit
  this live as `"Refresh token has been consumed"` when trying to reuse an
  already-used one, so the script must save the new one every run or the
  next refresh fails.
  - Runs on the host, not inside the backend container: `.env` is wired to
    containers via docker-compose's `env_file:`, not bind-mounted, so a
    script inside the container has no path back to it to write updates.
  - After running it, containers still need `docker compose up -d
    --force-recreate backend worker` — `restart` alone doesn't reread
    `.env` (known Docker/Compose behavior, documented earlier in this file).
- Verified live: obtained a fresh token pair via the manual OAuth flow one
  more time (last time needed, going forward `refresh_token.sh` suffices for
  60 days), then confirmed `POST /invoices/sync/xero` returns `200 OK` in
  ~1.5s against the real Xero API (previously only ever tested against an
  expired token, returning 502). Response was `[]` — correct, since both
  real synced invoices ($8,000 and $600) already exist from an earlier sync;
  dedup by `InvoiceID` skipped them rather than re-inserting.

## 2026-07-09 (currency display — found while verifying the fix above)

The recovery case above was arithmetically correct (both sides genuinely
INR, confirmed via the invoice's raw `CurrencyCode` field), but the UI
would have shown it as "$92,000" — the frontend always hardcoded a `$`
regardless of `Customer.currency`. Not just cosmetic: a Controller reading
"$92,000" reasonably assumes USD, a ~83x difference from the real ₹92,000
value. Directly touches Section 2's core trust concern.

- `api/types.ts`: added `formatCurrency(amount, currencyCode)` using the
  browser's `Intl.NumberFormat` (correct symbol/grouping per currency, with
  a graceful fallback for unrecognized codes) instead of hand-rolled `$`
  string concatenation.
- `UploadPage.tsx`, `CasesPage.tsx`, `CaseDetailPage.tsx`: every amount now
  renders in the relevant customer's actual currency.
- `CasesPage.tsx`'s "Total in view" line: cases can span customers with
  different currencies, so summing raw numbers across currencies would
  itself be meaningless — totals are now grouped per currency
  (e.g. "₹20,000.00 + $500.00") rather than blindly added together.
- Renamed the case-detail "Dollar delta" heading to "Delta" — it was
  sitting directly above non-USD figures.
- Verified live: same INR case now renders "₹20,000.00 / ₹100,000.00 /
  ₹80,000.00" throughout, screenshotted on both the case list and detail
  pages.

## 2026-07-09 (product_name field — tabular-contract matching)

Your follow-up report ("still not showing up") traced to a third cause the
previous fix didn't cover: this specific contract PDF is a structured
field/value table where the product name ("Enterprise AI License") sits in
a different row than the price clause. The extraction prompt was updated
to fold the product name into `source_clause_text`, but Cohere's small
model (`command-r7b`) didn't reliably follow that compound instruction —
verified live, the re-extraction still only captured "Annual Subscription
Fee" with no product name.

- Added a dedicated `product_name` field (schema, `ExtractedTerm`,
  `ContractTerm` model + migration `0005`) instead of relying on prompt
  compliance — a much more reliable structured-output ask than "embed X
  inside Y," and it doesn't compromise the clean, exact evidence quote
  Section 5 requires for `source_clause_text`.
- `reconciliation.py::_matches` now also checks word-overlap against
  `product_name` as a third matching path.
- Verified live end to end: re-extracted the same contract, got
  `product_name: "Enterprise AI License"` cleanly this time, ran
  reconciliation, and a real case appeared (expected ₹100,000, billed
  ₹8,000, delta ₹92,000, 100% confidence) — the exact case that had been
  missing for three run attempts in a row.
- 42/42 tests pass, including new coverage for product_name normalization
  and matching.

### Found, not yet fixed — currency is never tracked or displayed consistently

While verifying the above, noticed the UI always shows a hardcoded `$`
regardless of a customer's actual currency (`Customer.currency` — INR in
this case). It was harmless in this specific verification only because
both the contract and the Xero invoice happened to genuinely be INR
(confirmed via the invoice's raw `CurrencyCode` field) — but nothing
prevents a real cross-currency mismatch from being silently mislabeled as
USD. Flagged for a decision on scope before fixing.

## 2026-07-09 (real-data reconciliation gaps, found via your own live test)

Using your real Xero invoice against a real uploaded contract surfaced
three compounding, real issues — not a UI confusion problem.

### Fixed — customer currency defaulted to USD with no way to change it

The "Add customer" form never exposed a currency field, so every customer
silently defaulted to USD even when their actual contract was in INR (as
yours was). `unit_recognized` — a *critical* sanity check — then failed for
every INR price term (comparing "inr" against an assumed "usd"), hard-
capping confidence to ~0.375 and blocking 4 of 6 extracted terms from
auto-approving.

- `confidence.py`: `unit_recognized` now accepts a broad set of common ISO
  currency codes generally (`COMMON_CURRENCY_CODES`), not just the
  customer's configured currency + USD — a mismatch between the two no
  longer means "unrecognized," only a truly nonsensical unit does.
- `UploadPage.tsx`: "Add customer" now has a currency selector (the backend
  already supported this field; it just wasn't in the form). The customer
  dropdown also shows each customer's currency inline.

### Fixed — matching heuristic missed realistic invoice wording entirely

Your real Xero invoice line ("Enterprise AI License") matched zero
contract terms, because the matcher only looked for the literal words
"price"/"discount"/"escalator"/the term's unit inside the description —
vocabulary no real invoice line naturally contains.

- `reconciliation.py::_matches`: added a fallback that matches on any
  significant word (length > 3, excluding a generic-billing stopword list
  like "fee"/"monthly"/"billed"/"subscription") shared between the
  contract clause text and the invoice line description — e.g. "Enterprise
  Platform annual fee" now matches "Enterprise Platform seat fee".
  Documented honestly: if a clause and a line item share **no** vocabulary
  at all, no keyword-based matcher (this one included) can link them —
  that's this MVP's real, disclosed limitation (no embeddings/ML, per
  SKILL.md Section 8), not something papered over.

### Fixed — repeated "Sync from Xero" clicks created duplicate invoices

`_persist_normalized_invoices` now takes an optional `external_id_field`;
for Xero, invoices are deduped against `raw_payload["InvoiceID"]` scoped to
the customer, so re-syncing only imports genuinely new invoices. Verified
live: first sync imported 1 invoice, second sync imported 0, one row total
in the DB.

### Added — live-updating Ingestion page + reconciliation run history

The other half of the report: no way to tell whether an operation was
actually working. `GET /reconciliation/runs` already existed but was never
called from the frontend.

- `UploadPage.tsx` now polls every 3 seconds for contract/invoice status
  and reconciliation runs while the page is open — no manual reload needed
  to see extraction finish or a run complete.
- Added a "Reconciliation runs" list (status, timestamp, cases created,
  error if failed) directly on the Ingestion page.
- `GET /reconciliation/runs` now accepts a `customer_id` filter and returns
  `error`/`created_at` (previously omitted from the response schema).

Verified live end to end with real, non-keyword-matching data: an INR
contract clause "Enterprise AI Platform entitlement" correctly matched an
invoice line "Enterprise AI Platform seat" via the new word-overlap
fallback, producing a correct ₹20,000 recovery case (expected ₹100,000,
billed ₹80,000). 38/38 tests pass (including a caught-and-fixed bug in my
own first stopword list, which let "billed" cause a false match).

## 2026-07-09 (live Xero verification)

### Fixed — Xero connector returned empty line items for every invoice

Completed the live OAuth2 token exchange (via Postman's OAuth helper after
the manual browser/PowerShell flow kept losing the race against Xero's
short code expiry) and ran a real sync against the demo company. Found a
genuine bug immediately: a real $8,000 invoice ("Enterprise AI License")
synced with `line_items: []`. Checked the stored `raw_payload` — Xero's
`GET /Invoices` list endpoint returns `LineItems: []` by design, even
though `Total`/`SubTotal` show the real amount; full line item detail only
comes back from `GET /Invoices/{InvoiceID}`.

Had this shipped uncaught, every Xero-synced invoice would have silently
produced **zero recovery cases regardless of real discrepancies** —
reconciliation matches against `line_items`, so an empty array means no
term can ever match, no case can ever open, no leakage is ever found. A
quiet, total failure mode that unit tests with hand-written mock responses
couldn't have caught, since the mock would only be wrong in the same way I
was initially wrong about the API shape.

- `xero_connector.py`: now does a list call to get invoice IDs, then a
  detail fetch per invoice (same "list is a summary, detail needs a second
  call" shape `HubSpotConnector` already uses for deals/line-items).
- `test_xero_connector.py`: rewritten so the mock transport distinguishes
  list vs. detail requests by path and returns empty/full `LineItems`
  accordingly — a real regression test for this exact bug, not just
  updated to match new behavior.
- Re-verified live against the real account after the fix: the same
  invoice now syncs with its actual line item (`Enterprise AI License`,
  $8,000, qty 1).
- README's Xero section now documents this finding explicitly.

## 2026-07-09 (continued)

### Documented — Xero OAuth2 manual setup, corrected from live troubleshooting

Attempted a live end-to-end verification of the Xero connector (getting a
real access token against the free developer sandbox) and hit three
distinct, real Xero-side issues the original README instructions didn't
account for:

- `https://localhost/callback` as a redirect URI is rejected by Xero
  (`invalid_redirect_uri`) — switched the documented redirect URI to
  `https://oauth.pstmn.io/v1/callback` (Postman's real HTTPS
  redirect-catcher), which also displays the code directly instead of
  erroring.
- The scope `accounting.transactions`, used in Xero's own older examples,
  no longer exists on newer apps (`invalid_scope`) — the correct scope for
  reading invoices is `accounting.invoices.read`.
- Authorization codes expire in only a few minutes and are strictly
  single-use — the original instructions didn't warn about this, leading
  to `invalid_grant` ("expired" / "not found") on the first two exchange
  attempts.
- Plain `curl` in PowerShell is aliased to `Invoke-WebRequest` and doesn't
  accept `-u`/`-d` flags — documented a `curl.exe`-explicit form and a
  native `Invoke-RestMethod` alternative.

Updated the Xero section of the main README with all of the above so a
future attempt (by anyone) doesn't hit the same four issues in sequence.
Did not complete a live access-token exchange in this session (codes kept
expiring during the back-and-forth); the connector's own logic remains
verified via `tests/test_xero_connector.py`'s mocked-HTTP tests, which
don't depend on any of this.

## 2026-07-09

### Added — Xero connector (Phase 5, second live connector)

Requested as a way to make the connector layer "strong like ERP." Rejected
NetSuite/SAP (explicitly deferred in the spec until a real customer needs
one) and QuickBooks (being discontinued in India) in favor of Xero, which
has a free, region-unrestricted developer sandbox.

- `app/services/connectors/xero_connector.py`: pulls `ACCREC` (accounts
  receivable) invoices from Xero's Accounting API, normalized into the same
  invoice shape as CSV/HubSpot. Takes an already-obtained OAuth2 access
  token + tenant id rather than implementing the full authorization-code
  flow — that's a separate, larger scope (callback route, per-customer
  token storage, refresh rotation) not worth building speculatively.
- Unlike the HubSpot connector (built earlier, never wired into a route or
  tested), this one is wired into a real endpoint —
  `POST /invoices/sync/xero` — and a "Sync from Xero" button on the
  Ingestion page, and has unit tests using `httpx.MockTransport` (no live
  account needed to test the normalization logic).
- Added `xero` to the `source_system` enum (migration `0004`) and
  `XERO_ACCESS_TOKEN` / `XERO_TENANT_ID` config. README documents the
  manual token-acquisition steps against Xero's free demo company.
- Extended `test_architecture_invariants.py`'s coverage to include the new
  connector (still never imports the LLM extraction path).

### Fixed — case detail page gave no feedback on Confirm/Adjust/Dismiss

Reported: clicking Dismiss appeared to do nothing. It actually worked — the
status badge at the top of the page updated — but there was no feedback
near the action buttons themselves, and that badge is out of view once
scrolled down to Review action. Added a confirmation message directly in
the Review action card, disabled the buttons (with a "Working..." state)
while a request is in flight, and replaced the action buttons with a plain
status line once a case is already resolved/dismissed instead of leaving
them fully clickable with no visible effect. Also split the page's error
state in two (`loadError` vs `actionError`) after noticing the fix would
otherwise have made an action failure wipe the entire page via the
page-load error's early-return guard.

### Added — pushed to GitHub

First push of the repository. Ran a full credential scan before staging
anything (`.env`'s real JWT secret + Cohere key, no hardcoded secrets
anywhere in tracked files, no private key/cert files) and extended
`.gitignore` to exclude a few generated artifacts that would otherwise have
been committed: `.claude/settings.local.json` (local tool config, not
project code), `backend/celerybeat-schedule` (Celery's runtime scheduler
state, leaked onto the host via the bind mount), `frontend/*.tsbuildinfo`
(TypeScript's incremental build cache), and `.pytest_cache/` (redundant
with pytest's own self-written nested `.gitignore`, added for robustness).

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
