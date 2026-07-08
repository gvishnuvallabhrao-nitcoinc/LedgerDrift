# Testing docs

Sanitized, synthetic test fixtures for exercising the Ingestion → Verification
Queue → Reconciliation → Finance Review Queue flow end to end. No real
customer/contract data — everything here is made up for testing.

## Important: one customer per pair

The reconciliation engine matches **all** of a customer's approved contract
terms against **all** of that customer's invoices — it isn't scoped to a
single contract. If you upload two different test contracts under the same
customer, their terms can cross-match each other's invoice lines and the
results won't match the table below.

**Create a separate customer per row** in the Ingestion tab, and **always
prefix test customer names with `Test`** (e.g. "Test 01", "Test 02", ...) —
never reuse a real/demo customer name like "Globex Corp". This keeps test
data isolated from demo-ready data and lets you bulk-clean it afterwards:

```bash
docker compose exec backend python scripts/reset_demo_data.py --customer-prefix "Test" --delete-customer --yes
```

See `backend/scripts/reset_demo_data.py` (also documented in the main
README) for clearing a specific customer's data, or everything, before a
demo.

## Contracts (`contracts/`)

| File | Terms | Effective date |
|---|---|---|
| `01_price_only.txt` | Price: $200/seat | 2026-01-01 |
| `02_price_and_escalator.txt` | Price: $500/seat + 5% annual escalator | 2026-01-01 |
| `03_price_and_discount.txt` | Price: $300/seat + 15% loyalty discount | 2026-01-01 |
| `04_price_and_escalator.pdf` | Price: $750/seat + 8% annual escalator | 2026-01-01 (genuine PDF, verified extractable with pypdf — not a renamed .txt) |

All extracted terms land in the **Verification Queue** with `pending_review`
status (this is expected — see SKILL.md Section 5). Approve them there
before running reconciliation; they won't be eligible otherwise.

## Invoices (`invoices/`) and expected outcomes

Pair each invoice with the contract in the same row. All invoice dates
(2026-06-01) are after every contract's effective date (2026-01-01), so
escalators/discounts are expected to apply.

| Invoice | Pair with | Billed | Expected | Delta | Outcome |
|---|---|---|---|---|---|
| `01_price_only_no_leakage.csv` | `01_price_only.txt` | $200 | $200 | $0 | **No case** — billed correctly |
| `02_price_only_underbilled.csv` | `01_price_only.txt` | $150 | $200 | **+$50** | Recovery case — under-billed |
| `03_escalator_underbilled.csv` | `02_price_and_escalator.txt` | $500 | $525 (500 × 1.05) | **+$25** | Recovery case — escalator not applied |
| `04_discount_overbilled.csv` | `03_price_and_discount.txt` | $300 | $255 (300 × 0.85) | **−$45** | Recovery case — discount not applied (customer *over*-billed; delta is negative) |
| `05_discount_correct_no_case.csv` | `03_price_and_discount.txt` | $255 | $255 | $0 | **No case** — discount correctly applied |
| `06_pdf_contract_underbilled.csv` | `04_price_and_escalator.pdf` | $750 | $810 (750 × 1.08) | **+$60** | Recovery case — proves PDF-sourced terms reconcile identically to text-sourced ones |
| `07_multi_line_mixed.csv` | `01_price_only.txt` | $200 + $75 (2 lines) | $200 matched line, second line unmatched | $0 | **No case** — confirms an invoice line with no matching contract term (the $75 "Support add-on") is correctly ignored rather than misattributed |

## How to run one pairing

1. **Ingestion** tab → create a customer (e.g. "Test 01").
2. Upload the contract file for that row.
3. Wait a few seconds for the Celery worker to extract it (status flips to
   `extracted`), or watch `docker compose logs worker`.
4. **Verification queue** tab → approve every pending term for that
   contract (reject none, or the expected numbers above won't hold).
5. Back in **Ingestion**, upload the matching invoice CSV, then click
   **Run reconciliation for this customer**.
6. **Finance review queue** tab → confirm the case (or absence of one)
   matches the table above, including the exact `expected_amount`,
   `billed_amount`, and `delta_amount`.

## Notes on extraction confidence

With no LLM key configured, extraction uses the deterministic mock
extractor and every term lands around ~70% confidence (below the 75%
auto-approve threshold), so everything requires manual approval in step 4
above — this is expected, not a bug. With a real LLM key (Anthropic/OpenAI/
Cohere) configured, some terms may auto-approve instead if the model and
sanity checks are both confident; either way, approving manually in the
Verification Queue works the same.
