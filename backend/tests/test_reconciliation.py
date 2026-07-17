import uuid

from app.models.contract_term import ContractTerm, ReviewStatus, TermType
from app.services.reconciliation import _effective_on_or_before, _expected_amount_for_line_item, _matches


def make_term(
    term_type: TermType,
    value: float,
    unit: str,
    effective_date: str | None = "2026-01-01",
    source_clause_text: str = "test clause",
    product_name: str | None = None,
) -> ContractTerm:
    return ContractTerm(
        id=uuid.uuid4(),
        contract_id=uuid.uuid4(),
        term_type=term_type,
        value=value,
        unit=unit,
        effective_date=effective_date,
        confidence_score=0.9,
        source_clause_text=source_clause_text,
        product_name=product_name,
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

    expected, matched, breakdown = _expected_amount_for_line_item(line_item, [price, escalator], "2026-06-01")

    assert expected == 110.0
    assert len(matched) == 2
    assert [step["term_type"] for step in breakdown] == ["price", "escalator"]


def test_expected_amount_applies_percent_discount_multiplicatively():
    price = make_term(TermType.price, 18000.0, "usd")
    discount = make_term(TermType.discount, 20.0, "percent")
    line_item = {"description": "price discount adjusted license fee", "quantity": 1, "amount": 12000.0}

    expected, matched, breakdown = _expected_amount_for_line_item(line_item, [price, discount], "2026-06-01")

    assert expected == 14400.0
    assert len(matched) == 2
    assert breakdown[-1]["amount"] == "-20%"
    assert breakdown[-1]["running_total"] == 14400.0


def test_expected_amount_applies_currency_discount_subtractively():
    """Regression test: a real tabular contract stated "Year 1 Discount
    (20%)" with a dollar column of "-$3,600.00" on an $18,000 base — the
    LLM extracted the literal $3,600 (unit="usd"), a valid choice per
    extraction.py's schema. The discount loop previously always divided by
    100 as if unit were always percent, turning this into a *3600%*
    discount and producing a large negative "expected" amount instead of
    the correct $18,000 - $3,600 = $14,400."""
    price = make_term(TermType.price, 18000.0, "usd")
    discount = make_term(TermType.discount, 3600.0, "usd")
    line_item = {"description": "price discount adjusted license fee", "quantity": 1, "amount": 12000.0}

    expected, matched, breakdown = _expected_amount_for_line_item(line_item, [price, discount], "2026-06-01")

    assert expected == 14400.0
    assert len(matched) == 2
    assert breakdown[-1]["amount"] == "-3600 usd"
    assert breakdown[-1]["running_total"] == 14400.0


def test_expected_amount_bounds_a_one_time_discount_to_before_the_next_price_term():
    """Regression test, from a real contract: "Year 1 Discount" ($1,500, no
    end-date concept in the schema) alongside a full year-by-year billing
    table (Year 1 net $13,500 / Year 2 $15,750 / Year 3 $16,538, each its
    own dated price term). Before this fix, the discount kept applying to
    every year — Year 2 and Year 3 both computed the same wrong $14,250
    ($15,750 - $1,500) / $15,038 as Year 1, since nothing bounded the
    discount's effect to just the year it was declared for. (Uses a
    corrected $1,500 discount, not the $2,500 the live source contract
    actually states — that figure doesn't reconcile with the same
    contract's own "10%" label or "$13,500" stated total, a data-quality
    problem in the source document itself, orthogonal to this fix.)"""
    gross_2024 = make_term(TermType.price, 15000.0, "usd", "2024-01-01", source_clause_text="Annual Subscription Fee")
    net_2024 = make_term(TermType.price, 13500.0, "usd", "2024-01-01", source_clause_text="Year 1 Discount")
    price_2025 = make_term(TermType.price, 15750.0, "usd", "2025-01-01", source_clause_text="Annual Escalation")
    price_2026 = make_term(TermType.price, 16538.0, "usd", "2026-01-01", source_clause_text="Annual Escalation")
    discount = make_term(TermType.discount, 1500.0, "usd", "2024-01-01", source_clause_text="Year 1 Discount")
    all_terms = [gross_2024, net_2024, price_2025, price_2026, discount]

    line_2024 = {"description": "price discount escalation subscription", "quantity": 1, "amount": 13500.0}
    line_2025 = {"description": "price discount escalation subscription", "quantity": 1, "amount": 15750.0}
    line_2026 = {"description": "price discount escalation subscription", "quantity": 1, "amount": 16538.0}

    expected_2024, _, _ = _expected_amount_for_line_item(line_2024, all_terms, "2024-01-01")
    expected_2025, _, _ = _expected_amount_for_line_item(line_2025, all_terms, "2025-01-01")
    expected_2026, _, _ = _expected_amount_for_line_item(line_2026, all_terms, "2026-01-01")

    assert expected_2024 == 13500.0
    assert expected_2025 == 15750.0
    assert expected_2026 == 16538.0


def test_expected_amount_does_not_stack_escalator_on_an_explicit_price_schedule():
    """Regression test, from a live evidence-panel mismatch: a contract
    carried both an explicit year-by-year billing schedule (Year 1 $17,000 /
    Year 2 $21,000 / Year 3 $22,050, each its own dated price term) AND a
    restated "5% annual escalation" as a separate escalator term. For the
    Year 2 invoice, both the Year 2 price ($21,000) and the escalator matched
    and the escalator was applied on top, computing $21,000 * 1.05 = $22,050
    instead of the schedule's own $21,000 — double-counting the escalation
    the schedule had already baked in. The schedule is authoritative; the
    escalator must not stack onto a later (non-base) schedule entry."""
    esc = make_term(TermType.escalator, 5.0, "percent", "2025-04-01", source_clause_text="5% annual escalation")
    y1 = make_term(TermType.price, 17000.0, "usd", "2024-04-01", source_clause_text="Year 1 Contract Fee")
    y2 = make_term(TermType.price, 21000.0, "usd", "2025-04-01", source_clause_text="Year 2 Contract Fee")
    y3 = make_term(TermType.price, 22050.0, "usd", "2026-04-01", source_clause_text="Year 3 Contract Fee")
    all_terms = [esc, y1, y2, y3]

    line = {"description": "price escalation annual contract fee", "quantity": 1, "amount": 19500.0}

    expected_y1, _, _ = _expected_amount_for_line_item(line, all_terms, "2024-04-01")
    expected_y2, _, breakdown_y2 = _expected_amount_for_line_item(line, all_terms, "2025-04-01")
    expected_y3, _, _ = _expected_amount_for_line_item(line, all_terms, "2026-04-01")

    assert expected_y1 == 17000.0
    assert expected_y2 == 21000.0
    assert expected_y3 == 22050.0
    # The escalator is fully suppressed for the schedule year, not merely
    # reordered — no escalator step should survive in the breakdown.
    assert not [step for step in breakdown_y2 if step["term_type"] == "escalator"]


def test_expected_amount_does_not_double_count_a_duplicated_contract_upload():
    """Regression test: the same contract PDF was uploaded twice for a
    customer, producing two identical "Year 1 Discount (20%)" terms (same
    type/value/unit/date/clause text, different ids). Both matched the same
    invoice line and both were applied, silently doubling the discount
    ($18,000 -> $10,800 instead of the correct $14,400)."""
    price = make_term(TermType.price, 18000.0, "usd", source_clause_text="Annual Subscription Fee")
    discount_1 = make_term(TermType.discount, 3600.0, "usd", source_clause_text="Year 1 Discount")
    discount_2 = make_term(TermType.discount, 3600.0, "usd", source_clause_text="Year 1 Discount")
    line_item = {"description": "price discount adjusted license fee", "quantity": 1, "amount": 12000.0}

    expected, matched, breakdown = _expected_amount_for_line_item(
        line_item, [price, discount_1, discount_2], "2026-06-01"
    )

    assert expected == 14400.0
    assert len([step for step in breakdown if step["term_type"] == "discount"]) == 1


def test_expected_amount_ignores_terms_not_yet_effective():
    price = make_term(TermType.price, 100.0, "usd")
    future_escalator = make_term(TermType.escalator, 10.0, "percent", effective_date="2099-01-01")
    line_item = {"description": "price escalator seat fee", "quantity": 1, "amount": 100.0}

    expected, matched, _breakdown = _expected_amount_for_line_item(line_item, [price, future_escalator], "2026-06-01")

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

    expected, matched, _breakdown = _expected_amount_for_line_item(line_item, [price], "2026-06-01")

    assert expected == 100.0
    assert len(matched) == 1


# --- Regression tests: word-overlap fallback for realistic (non-keyword) invoice text ---


def test_matches_via_shared_significant_word_when_no_keyword_present():
    """Live-testing bug: a real Xero invoice line ('Enterprise Platform seat
    fee') doesn't contain the literal word 'price', so the old keyword-only
    matcher missed it entirely even though the contract clause clearly
    describes the same product."""
    term = make_term(
        TermType.price, 500.0, "usd", source_clause_text="Section 4.1 - Enterprise Platform annual fee"
    )
    assert _matches(term, {"description": "Enterprise Platform seat fee"})


def test_no_match_when_no_vocabulary_overlap_at_all():
    """Honest limitation: if the clause and the line item share no words at
    all, no keyword-based matcher (this one included) can link them."""
    term = make_term(TermType.price, 500.0, "usd", source_clause_text="Annual Subscription Fee")
    assert not _matches(term, {"description": "Enterprise AI License"})


def test_generic_billing_words_alone_do_not_cause_a_false_match():
    """'Fee', 'monthly', 'subscription' etc. appear on almost every line
    item regardless of product — matching on those alone would wrongly
    link unrelated terms."""
    term = make_term(TermType.price, 500.0, "usd", source_clause_text="Support Fee, billed monthly")
    assert not _matches(term, {"description": "License Fee, billed monthly"})


# --- Regression tests: product_name as matching vocabulary for tabular contracts ---


def test_matches_via_product_name_when_clause_text_is_generic():
    """Live-testing bug: a real structured/tabular contract had 'Enterprise
    AI License' as a Product Name field in a different row than the price,
    so the extracted source_clause_text for the price was just 'Annual
    Subscription Fee' — no vocabulary overlap with the invoice line at all.
    product_name (extracted separately) is what makes this matchable."""
    term = make_term(
        TermType.price,
        100_000.0,
        "INR",
        source_clause_text="Annual Subscription Fee",
        product_name="Enterprise AI License",
    )
    assert _matches(term, {"description": "Enterprise AI License"})


def test_no_match_when_product_name_also_shares_no_vocabulary():
    """Still an honest limitation when even product_name doesn't help."""
    term = make_term(
        TermType.price,
        100_000.0,
        "INR",
        source_clause_text="Annual Subscription Fee",
        product_name="Widget Pro",
    )
    assert not _matches(term, {"description": "Enterprise AI License"})
