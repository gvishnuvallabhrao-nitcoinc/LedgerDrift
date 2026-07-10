"""Item 2 (ROI dashboard): the aggregation math behind the numbers the CFO
buyer sees. Definitions under test: "identified" = all non-dismissed cases
split by delta sign; dismissed cases are excluded from identified leakage
(a human judged them not real) but reported separately; amounts are never
summed across currencies.
"""
import uuid
from datetime import datetime, timezone

from app.models.recovery_case import CaseStatus, RecoveryCase
from app.services.dashboard import build_dashboard


def make_case(
    customer_id: uuid.UUID,
    delta: float,
    status: CaseStatus = CaseStatus.open,
    created_at: datetime = datetime(2026, 6, 15, tzinfo=timezone.utc),
) -> RecoveryCase:
    return RecoveryCase(
        id=uuid.uuid4(),
        org_id=uuid.uuid4(),
        customer_id=customer_id,
        contract_term_id=uuid.uuid4(),
        invoice_id=uuid.uuid4(),
        expected_amount=100.0 + delta,
        billed_amount=100.0,
        delta_amount=delta,
        confidence_score=0.9,
        status=status,
        evidence={},
        created_at=created_at,
    )


CUST = uuid.uuid4()
USD = {CUST: "USD"}


def test_identified_splits_recoverable_from_overbilled():
    cases = [make_case(CUST, 50.0), make_case(CUST, 200.0), make_case(CUST, -45.0)]

    result = build_dashboard(cases, USD)

    [bucket] = result["totals"]
    assert bucket["currency"] == "USD"
    assert bucket["identified_recoverable"] == 250.0
    assert bucket["identified_overbilled"] == -45.0
    assert bucket["identified_count"] == 3


def test_dismissed_cases_are_excluded_from_identified_but_reported():
    """A dismissed case is one a human judged not worth pursuing — counting
    it as 'leakage identified' would inflate the headline ROI number with
    known non-leaks."""
    cases = [
        make_case(CUST, 100.0),
        make_case(CUST, 999.0, status=CaseStatus.dismissed),
    ]

    result = build_dashboard(cases, USD)

    [bucket] = result["totals"]
    assert bucket["identified_recoverable"] == 100.0
    assert bucket["identified_count"] == 1
    assert bucket["dismissed_total"] == 999.0
    assert bucket["dismissed_count"] == 1


def test_status_buckets_pending_vs_resolved():
    cases = [
        make_case(CUST, 10.0, status=CaseStatus.open),
        make_case(CUST, 20.0, status=CaseStatus.in_review),
        make_case(CUST, 30.0, status=CaseStatus.resolved),
    ]

    result = build_dashboard(cases, USD)

    [bucket] = result["totals"]
    assert bucket["pending_total"] == 30.0
    assert bucket["pending_count"] == 2
    assert bucket["resolved_total"] == 30.0
    assert bucket["resolved_count"] == 1


def test_currencies_are_never_summed_together():
    """An org-wide view spanning an INR and a USD customer must produce two
    separate buckets — ₹92,000 + $50 is not a number."""
    inr_cust = uuid.uuid4()
    cases = [make_case(CUST, 50.0), make_case(inr_cust, 92000.0)]

    result = build_dashboard(cases, {CUST: "USD", inr_cust: "INR"})

    assert [b["currency"] for b in result["totals"]] == ["INR", "USD"]
    by_currency = {b["currency"]: b for b in result["totals"]}
    assert by_currency["USD"]["identified_recoverable"] == 50.0
    assert by_currency["INR"]["identified_recoverable"] == 92000.0


def test_trend_groups_by_month_in_order():
    cases = [
        make_case(CUST, 10.0, created_at=datetime(2026, 7, 1, tzinfo=timezone.utc)),
        make_case(CUST, 5.0, created_at=datetime(2026, 5, 20, tzinfo=timezone.utc)),
        make_case(CUST, -8.0, created_at=datetime(2026, 5, 25, tzinfo=timezone.utc)),
    ]

    result = build_dashboard(cases, USD)

    assert [(p["month"], p["recoverable"], p["overbilled"], p["case_count"]) for p in result["trend"]] == [
        ("2026-05", 5.0, -8.0, 2),
        ("2026-07", 10.0, 0.0, 1),
    ]


def test_trend_includes_dismissed_cases():
    """The trend answers 'how much did the system flag over time' — a case
    later dismissed was still flagged that month; excluding it would
    rewrite history as decisions change."""
    cases = [make_case(CUST, 40.0, status=CaseStatus.dismissed)]

    result = build_dashboard(cases, USD)

    assert result["trend"][0]["recoverable"] == 40.0
    assert result["trend"][0]["case_count"] == 1


def test_empty_input_gives_empty_dashboard():
    result = build_dashboard([], {})
    assert result == {"totals": [], "trend": []}
