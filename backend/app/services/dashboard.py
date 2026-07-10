"""ROI dashboard aggregation (roadmap item 2): every number the CFO buyer
persona actually renews on — total leakage identified, recovered, dismissed,
still open — already lives in recovery_cases; this only aggregates it.

Pure functions over already-loaded rows (dataset sizes are a per-org case
list, tiny at MVP scale) so the aggregation logic is unit-testable without a
DB, consistent with the rest of the test suite.

Amounts are grouped per currency, never summed across currencies — an
"all customers" total blending INR and USD into one number would be
meaningless (same convention the Finance Review Queue's "Total in view"
already follows).
"""
from collections import defaultdict
from datetime import datetime

from app.models.recovery_case import CaseStatus, RecoveryCase

# Statuses that count as "still needs a decision" — open plus in_review.
PENDING_STATUSES = (CaseStatus.open, CaseStatus.in_review)


def _month_key(created_at: datetime) -> str:
    return created_at.strftime("%Y-%m")


def build_dashboard(cases: list[RecoveryCase], currency_by_customer: dict) -> dict:
    """currency_by_customer maps customer_id -> ISO currency code. Returns:

    totals: one entry per currency —
      identified_recoverable / identified_overbilled: sums of positive /
        negative deltas across all non-dismissed cases (the headline
        "leakage identified" split, consistent with the Recoverable /
        Over-billed badge convention; delta = expected - billed).
      pending_total/count: open + in_review.
      resolved_total/count: confirmed & recovered.
      dismissed_total/count: what the matcher flagged that a human judged
        not worth pursuing — context on precision, not on leakage.
    trend: per (month, currency), recoverable/overbilled sums and case
      count, ordered by month ascending — months come from case created_at.
    """
    totals: dict[str, dict] = {}
    trend: dict[tuple[str, str], dict] = defaultdict(
        lambda: {"recoverable": 0.0, "overbilled": 0.0, "case_count": 0}
    )

    for case in cases:
        currency = (currency_by_customer.get(case.customer_id) or "USD").upper()
        bucket = totals.setdefault(
            currency,
            {
                "currency": currency,
                "identified_recoverable": 0.0,
                "identified_overbilled": 0.0,
                "identified_count": 0,
                "pending_total": 0.0,
                "pending_count": 0,
                "resolved_total": 0.0,
                "resolved_count": 0,
                "dismissed_total": 0.0,
                "dismissed_count": 0,
            },
        )
        delta = float(case.delta_amount)

        if case.status == CaseStatus.dismissed:
            bucket["dismissed_total"] += delta
            bucket["dismissed_count"] += 1
        else:
            bucket["identified_count"] += 1
            if delta >= 0:
                bucket["identified_recoverable"] += delta
            else:
                bucket["identified_overbilled"] += delta
            if case.status == CaseStatus.resolved:
                bucket["resolved_total"] += delta
                bucket["resolved_count"] += 1
            elif case.status in PENDING_STATUSES:
                bucket["pending_total"] += delta
                bucket["pending_count"] += 1

        month = _month_key(case.created_at)
        point = trend[(month, currency)]
        point["case_count"] += 1
        if delta >= 0:
            point["recoverable"] += delta
        else:
            point["overbilled"] += delta

    for bucket in totals.values():
        for key, value in bucket.items():
            if isinstance(value, float):
                bucket[key] = round(value, 2)

    trend_out = [
        {
            "month": month,
            "currency": currency,
            "recoverable": round(point["recoverable"], 2),
            "overbilled": round(point["overbilled"], 2),
            "case_count": point["case_count"],
        }
        for (month, currency), point in sorted(trend.items())
    ]

    return {
        "totals": sorted(totals.values(), key=lambda b: b["currency"]),
        "trend": trend_out,
    }
