from app.core.config import get_settings
from app.services.confidence import combine_confidence, run_sanity_checks

settings = get_settings()


def test_sanity_checks_pass_for_plausible_escalator():
    result = run_sanity_checks("escalator", 3.0, "percent", "2026-01-01")
    assert result.passed
    assert all(result.checks.values())


def test_sanity_checks_fail_for_implausible_escalator():
    result = run_sanity_checks("escalator", 300.0, "percent", "2026-01-01")
    assert not result.passed
    assert result.checks["value_in_plausible_range"] is False


def test_sanity_checks_fail_for_unparseable_date():
    result = run_sanity_checks("price", 100.0, "usd", "not-a-date")
    assert not result.passed
    assert result.checks["date_parses"] is False


def test_combined_confidence_high_when_model_confident_and_sanity_passes():
    sanity = run_sanity_checks("price", 500.0, "usd", "2026-01-01")
    score = combine_confidence(0.95, sanity)
    assert score >= settings.extraction_confidence_threshold


def test_combined_confidence_capped_when_sanity_fails_even_if_model_confident():
    sanity = run_sanity_checks("escalator", 300.0, "percent", "2026-01-01")
    score = combine_confidence(0.99, sanity)
    assert score < settings.extraction_confidence_threshold
    assert score <= 0.5


def test_sanity_checks_catch_percent_reported_as_decimal_fraction():
    """Regression test: a live Cohere extraction once returned 0.06 for '6%'
    instead of 6 — this must be caught even if the model is confident."""
    result = run_sanity_checks("escalator", 0.06, "percent", "2026-01-01")
    assert not result.passed
    assert result.checks["percent_not_fraction"] is False


def test_sanity_checks_allow_whole_number_percent():
    result = run_sanity_checks("discount", 10.0, "percent", "2026-01-01")
    assert result.checks["percent_not_fraction"] is True


def test_sanity_checks_allow_zero_percent():
    result = run_sanity_checks("discount", 0.0, "percent", "2026-01-01")
    assert result.checks["percent_not_fraction"] is True


def test_currency_denominated_discount_is_plausible():
    """Regression test: a live tabular contract stated "Year 1 Discount
    (20%)" with a dollar amount column of "-$3,600.00" — the LLM extracted
    the literal $3,600 figure with unit="usd" rather than the percentage,
    a valid choice per extraction.py's schema. value_in_plausible_range
    previously always used the percent range (0-100) for every discount
    regardless of unit, so 3600 failed as "not a plausible percent" even
    though it's a perfectly plausible dollar discount on an $18,000
    contract — tanking confidence to 37.5% and forcing pending_review on a
    correct extraction."""
    result = run_sanity_checks("discount", 3600.0, "usd", "2026-01-01")
    assert result.checks["value_in_plausible_range"] is True
    assert result.passed


def test_percent_denominated_discount_still_bounded_to_100():
    result = run_sanity_checks("discount", 300.0, "percent", "2026-01-01")
    assert result.checks["value_in_plausible_range"] is False


# --- Regression tests: effective_date must not be required for every term_type ---


def test_price_with_no_date_passes_sanity_and_confidence_is_not_capped():
    """The exact reported bug: 'Section 1 - Pricing. $100 per seat' has no
    date anywhere in the source text. A missing date on a price term is
    normal, not a red flag — it must not fail date_parses or cap confidence."""
    sanity = run_sanity_checks("price", 100.0, "usd", None)
    assert sanity.checks["date_parses"] is True
    assert sanity.passed

    score = combine_confidence(0.9, sanity)
    assert score >= settings.extraction_confidence_threshold


def test_entitlement_with_no_date_passes_sanity():
    sanity = run_sanity_checks("entitlement", 50.0, "usd", None)
    assert sanity.checks["date_parses"] is True
    assert sanity.passed


def test_escalator_still_requires_a_date():
    """Escalators are inherently time-bound — unlike price, a missing date
    here is a real gap, not a false positive."""
    sanity = run_sanity_checks("escalator", 5.0, "percent", None)
    assert sanity.checks["date_parses"] is False
    assert not sanity.passed


def test_discount_requires_date_unless_no_expiration():
    without_flag = run_sanity_checks("discount", 10.0, "percent", None, no_expiration=False)
    assert without_flag.checks["date_parses"] is False

    with_flag = run_sanity_checks("discount", 10.0, "percent", None, no_expiration=True)
    assert with_flag.checks["date_parses"] is True
    assert with_flag.passed


def test_present_but_unparseable_date_still_fails_regardless_of_term_type():
    """A date that IS present but garbage is always a real problem — the
    per-term-type carve-out only applies to a genuinely *absent* date."""
    sanity = run_sanity_checks("price", 100.0, "usd", "not-a-date")
    assert sanity.checks["date_parses"] is False


# --- Regression tests: only CRITICAL check failures hard-cap confidence ---


def test_contextual_only_failure_does_not_hard_cap():
    """A required-but-missing date (contextual) should lower the score
    proportionally, not slam it down to the same <=0.5 ceiling as a wrong
    dollar value (critical) would."""
    sanity = run_sanity_checks("escalator", 5.0, "percent", None)  # date_parses fails, nothing else does
    assert not sanity.passed

    score = combine_confidence(0.95, sanity)
    # Old hard-cap formula would give at most 0.5 * (3/4) = 0.375 here.
    assert score > 0.5


def test_critical_failure_still_hard_caps():
    sanity = run_sanity_checks("escalator", 300.0, "percent", "2026-01-01")  # implausible value
    assert not sanity.passed

    score = combine_confidence(0.99, sanity)
    assert score <= 0.5


# --- Regression test: a legitimate non-USD currency must not fail unit_recognized ---


def test_non_usd_currency_is_recognized_even_when_contract_currency_is_wrong():
    """Live-testing bug: a customer record defaulted to USD (the 'Add
    customer' form didn't expose a currency field), so an INR contract's
    'INR' unit failed unit_recognized against the wrong assumed currency —
    a critical check, so it hard-capped confidence and blocked every price
    term from auto-approving. unit_recognized must accept common real
    currencies generally, not just whatever the customer record happens to
    have configured."""
    sanity = run_sanity_checks("price", 8_300_000.0, "INR", "2026-01-01", contract_currency="USD")
    assert sanity.checks["unit_recognized"] is True


def test_unrecognized_unit_still_fails():
    sanity = run_sanity_checks("price", 100.0, "bananas", "2026-01-01", contract_currency="USD")
    assert sanity.checks["unit_recognized"] is False
