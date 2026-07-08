import uuid

from app.models.contract_term import ContractTerm, ReviewStatus, TermType
from app.services.reconciliation import _effective_on_or_before, _expected_amount_for_line_item, _matches


def make_term(
    term_type: TermType, value: float, unit: str, effective_date: str | None = "2026-01-01"
) -> ContractTerm:
    return ContractTerm(
        id=uuid.uuid4(),
        contract_id=uuid.uuid4(),
        term_type=term_type,
        value=value,
        unit=unit,
        effective_date=effective_date,
        confidence_score=0.9,
        source_clause_text="test clause",
        source_location="p1",
        review_status=ReviewStatus.auto_approved,
        sanity_checks={},
    )


def test_matches_by_term_type_keyword():
    term = make_term(TermType.price, 100.0, "usd")
    assert _matches(term, {"description": "Base price for platform license"})
    assert not _matches(term, {"description": "Support add-on"})


def test_expected_amount_applies_escalator_on_top_of_price():
    price = make_term(TermType.price, 100.0, "usd")
    escalator = make_term(TermType.escalator, 10.0, "percent")
    line_item = {"description": "price escalator adjusted seat fee", "quantity": 1, "amount": 100.0}

    expected, matched = _expected_amount_for_line_item(line_item, [price, escalator], "2026-06-01")

    assert expected == 110.0
    assert len(matched) == 2


def test_expected_amount_ignores_terms_not_yet_effective():
    price = make_term(TermType.price, 100.0, "usd")
    future_escalator = make_term(TermType.escalator, 10.0, "percent", effective_date="2099-01-01")
    line_item = {"description": "price escalator seat fee", "quantity": 1, "amount": 100.0}

    expected, matched = _expected_amount_for_line_item(line_item, [price, future_escalator], "2026-06-01")

    assert expected == 100.0
    assert len(matched) == 1


# --- Regression tests: a missing effective_date must mean "unconstrained", not "never eligible" ---


def test_effective_on_or_before_treats_missing_date_as_unconstrained():
    assert _effective_on_or_before(None, "2026-06-01") is True


def test_expected_amount_matches_dateless_price_term_regardless_of_invoice_date():
    """A price term with no effective_date (e.g. 'Section 1 - Pricing. $100
    per seat', no date anywhere in the contract) must still be usable in
    reconciliation — not silently excluded from every invoice."""
    price = make_term(TermType.price, 100.0, "usd", effective_date=None)
    line_item = {"description": "price seat fee", "quantity": 1, "amount": 80.0}

    expected, matched = _expected_amount_for_line_item(line_item, [price], "2026-06-01")

    assert expected == 100.0
    assert len(matched) == 1
