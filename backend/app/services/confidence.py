"""Rules-based sanity checks that back up the model-reported confidence score.

Per Section 5, every extracted field's confidence is:
  model-reported confidence  PLUS  a rules-based sanity check.
Neither signal alone is trusted enough to auto-approve a term.
"""
from dataclasses import dataclass, field

from dateutil import parser as date_parser

# Plausible ranges used purely as sanity bounds, not business logic.
# "discount" is deliberately absent — a discount is legitimately extracted
# either as a percent (0-100) or a flat currency amount (see the "usd,
# percent, usd_per_unit" unit options in extraction.py's schema; a tabular
# contract stating "-$3,600.00" next to a "20%" label is real, common
# input), and the two need different plausible ranges. Resolved in
# run_sanity_checks() based on whether the term's unit is percent-shaped.
PLAUSIBLE_RANGES = {
    "escalator": (0.0, 25.0),   # % annual escalator
    "price": (0.0, 10_000_000.0),
    "entitlement": (0.0, 10_000_000.0),
}
DISCOUNT_PERCENT_RANGE = (0.0, 100.0)
DISCOUNT_CURRENCY_RANGE = (0.0, 10_000_000.0)

# Common ISO 4217 currency codes, checked in addition to the contract's own
# configured currency — found via live testing that hardcoding only
# {contract_currency, "usd"} wrongly failed unit_recognized (and therefore
# hard-capped confidence) for a completely legitimate INR contract, because
# the customer record defaulted to USD and nothing had corrected it. A
# recognized-but-mismatched currency is still a real signal worth having
# (e.g. it'll still reject "bananas" as a unit), just not this falsely
# narrow.
COMMON_CURRENCY_CODES = {
    "usd", "eur", "gbp", "inr", "aud", "cad", "jpy", "cny", "sgd", "aed",
    "chf", "nzd", "zar", "brl", "mxn", "hkd", "sek", "nok", "dkk",
}

# Checks that bear on whether the extracted *value* itself is trustworthy —
# a failure here means the dollar figure could be wrong, which is the exact
# risk Section 5 exists to prevent. These hard-cap the combined score.
CRITICAL_CHECKS = frozenset(
    {"value_in_plausible_range", "value_non_negative", "unit_recognized", "percent_not_fraction"}
)
# Checks that bear on *when* a term applies, not whether its value is right
# (currently just date_parses). A failure here still lowers the score, but
# proportionally rather than hard-capping — see combine_confidence.
CONTEXTUAL_CHECKS = frozenset({"date_parses"})


@dataclass
class SanityResult:
    passed: bool
    checks: dict = field(default_factory=dict)


def _is_date_required(term_type: str, no_expiration: bool) -> bool:
    """Escalators are inherently time-bound. Discounts need a date unless
    the clause explicitly says it doesn't expire. Price and entitlement
    terms often have no associated date at all — that's normal, not a
    red flag (SKILL.md's date_parses check previously required this for
    every term type, which unfairly capped confidence on flat prices)."""
    if term_type == "escalator":
        return True
    if term_type == "discount":
        return not no_expiration
    return False


def run_sanity_checks(
    term_type: str,
    value: float,
    unit: str,
    effective_date: str | None,
    contract_currency: str = "USD",
    no_expiration: bool = False,
) -> SanityResult:
    checks: dict[str, bool] = {}
    is_percent = unit.lower() in {"percent", "%"}

    # 1. Value is within a plausible range for its term type. Discount is
    #    special-cased: its range depends on whether it's percent- or
    #    currency-denominated (see PLAUSIBLE_RANGES' comment above).
    if term_type == "discount":
        low, high = DISCOUNT_PERCENT_RANGE if is_percent else DISCOUNT_CURRENCY_RANGE
    else:
        low, high = PLAUSIBLE_RANGES.get(term_type, (0.0, float("inf")))
    checks["value_in_plausible_range"] = low <= value <= high

    # 2. Value is non-negative (no term type in this product is legitimately negative).
    checks["value_non_negative"] = value >= 0

    # 3. Effective date: only required for term types where a date is
    #    inherently meaningful (see _is_date_required). A missing date on a
    #    term that doesn't need one is fine; a date that's present but
    #    unparseable is always a failure regardless of term type.
    if effective_date:
        try:
            date_parser.isoparse(effective_date)
            checks["date_parses"] = True
        except (ValueError, TypeError):
            checks["date_parses"] = False
    else:
        checks["date_parses"] = not _is_date_required(term_type, no_expiration)

    # 4. Unit/currency consistency: monetary terms should be tagged with a
    #    recognized currency (the contract's own, or any common ISO code —
    #    see COMMON_CURRENCY_CODES) or a recognized percent label.
    monetary_units = COMMON_CURRENCY_CODES | {contract_currency.lower()}
    monetary_units |= {f"{code}_per_unit" for code in monetary_units}
    checks["unit_recognized"] = is_percent or unit.lower() in monetary_units

    # 5. Percent values reported as a decimal fraction (e.g. 0.06 for "6%")
    #    instead of a whole-number percentage are a known LLM inconsistency
    #    across providers — catch it here rather than trusting the prompt.
    if is_percent:
        checks["percent_not_fraction"] = value == 0 or value >= 1

    passed = all(checks.values())
    return SanityResult(passed=passed, checks=checks)


def combine_confidence(model_confidence: float, sanity: SanityResult) -> float:
    """Blend the model's self-reported confidence with rules-based sanity checks.

    A *critical* sanity failure (value range, sign, unit, percent-as-fraction)
    caps the combined score hard — a fluent-sounding LLM extraction that gets
    the dollar value wrong must never look "confident" to the routing step.
    A *contextual* failure (currently just date_parses, and only when a date
    was actually required — see _is_date_required) instead lowers the score
    proportionally through the normal weighted blend below: it's a real data
    gap worth flagging, but it doesn't itself mean the dollar value is wrong.
    """
    model_confidence = max(0.0, min(1.0, model_confidence))
    if not sanity.checks:
        return 0.0

    sanity_score = sum(1 for v in sanity.checks.values() if v) / len(sanity.checks)
    critical_failed = any(
        not passed for name, passed in sanity.checks.items() if name in CRITICAL_CHECKS
    )

    if critical_failed:
        # Hard cap: at most 0.5, further scaled down by how many checks failed.
        return round(min(model_confidence, 0.5) * sanity_score, 4)

    return round((model_confidence * 0.7) + (sanity_score * 0.3), 4)
