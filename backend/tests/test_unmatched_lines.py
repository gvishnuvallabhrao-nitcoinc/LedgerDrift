"""Item 1 (Unmatched invoice lines view): the automatic matcher's silent
false negatives must be surfaceable, and a human-asserted link must compute
expected/breakdown through the exact same arithmetic as an automatic match.
"""
import uuid

from app.models.contract_term import ContractTerm, ReviewStatus, TermType
from app.models.invoice import Invoice, SourceSystem
from app.services.reconciliation import apply_matched_terms, find_unmatched_line_items


def make_term(
    term_type: TermType,
    value: float,
    unit: str,
    source_clause_text: str = "test clause",
) -> ContractTerm:
    return ContractTerm(
        id=uuid.uuid4(),
        contract_id=uuid.uuid4(),
        term_type=term_type,
        value=value,
        unit=unit,
        effective_date="2026-01-01",
        confidence_score=0.9,
        source_clause_text=source_clause_text,
        source_location="p1",
        review_status=ReviewStatus.auto_approved,
        sanity_checks={},
    )


def make_invoice(line_items: list[dict]) -> Invoice:
    return Invoice(
        id=uuid.uuid4(),
        org_id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        source_system=SourceSystem.csv,
        invoice_date="2026-06-01",
        line_items=line_items,
    )


def test_line_with_no_vocabulary_overlap_is_reported_unmatched():
    """The exact failure mode this view exists for: clause and line item
    share no words, the matcher can never link them, and previously nothing
    anywhere surfaced that."""
    term = make_term(TermType.price, 500.0, "usd", source_clause_text="Annual Subscription Fee")
    invoice = make_invoice(
        [{"description": "Enterprise AI License", "quantity": 1, "unit_price": 400.0, "amount": 400.0}]
    )

    unmatched = find_unmatched_line_items([invoice], [term])

    assert len(unmatched) == 1
    assert unmatched[0]["description"] == "Enterprise AI License"
    assert unmatched[0]["invoice_id"] == str(invoice.id)
    assert unmatched[0]["line_index"] == 0
    assert unmatched[0]["amount"] == 400.0


def test_matched_lines_are_not_reported():
    term = make_term(TermType.price, 500.0, "usd", source_clause_text="Enterprise Platform annual fee")
    invoice = make_invoice(
        [
            # Shares "enterprise"/"platform" with the clause — auto-matches.
            {"description": "Enterprise Platform seat fee", "quantity": 1, "unit_price": 500.0, "amount": 500.0},
            # Shares nothing — unmatched.
            {"description": "Consulting retainer", "quantity": 1, "unit_price": 75.0, "amount": 75.0},
        ]
    )

    unmatched = find_unmatched_line_items([invoice], [term])

    assert len(unmatched) == 1
    assert unmatched[0]["description"] == "Consulting retainer"
    assert unmatched[0]["line_index"] == 1


def test_already_manually_linked_lines_are_excluded():
    """A manual link doesn't change what the automatic matcher sees, so
    without this exclusion a linked line would sit in the unmatched view
    forever, looking perpetually un-handled."""
    term = make_term(TermType.price, 500.0, "usd", source_clause_text="Annual Subscription Fee")
    invoice = make_invoice(
        [{"description": "Enterprise AI License", "quantity": 1, "unit_price": 400.0, "amount": 400.0}]
    )

    unmatched = find_unmatched_line_items([invoice], [term], already_linked={(str(invoice.id), 0)})

    assert unmatched == []


def test_no_terms_at_all_reports_every_line_unmatched():
    invoice = make_invoice(
        [{"description": "Anything at all", "quantity": 2, "unit_price": 50.0, "amount": 100.0}]
    )

    unmatched = find_unmatched_line_items([invoice], [])

    assert len(unmatched) == 1
    assert unmatched[0]["quantity"] == 2.0


def test_apply_matched_terms_forces_a_link_the_matcher_could_not_make():
    """The manual-match path: clause 'Annual Subscription Fee' vs. line
    'Enterprise AI License' share no vocabulary (the matcher's honest
    limitation, see test_no_match_when_no_vocabulary_overlap_at_all), but a
    human knows they're the same product. Forcing the term through
    apply_matched_terms must produce the same expected/breakdown an
    automatic match of that term would have."""
    term = make_term(TermType.price, 500.0, "usd", source_clause_text="Annual Subscription Fee")
    line_item = {"description": "Enterprise AI License", "quantity": 1, "unit_price": 400.0, "amount": 400.0}

    expected, breakdown = apply_matched_terms(line_item, [term])

    assert expected == 500.0  # the leak an automatic match could never surface: 500 - 400 = 100
    assert len(breakdown) == 1
    assert breakdown[0]["term_type"] == "price"
    assert breakdown[0]["running_total"] == 500.0


def test_apply_matched_terms_respects_quantity():
    term = make_term(TermType.price, 200.0, "usd", source_clause_text="Per-seat fee")
    line_item = {"description": "Seats", "quantity": 3, "unit_price": 150.0, "amount": 450.0}

    expected, _breakdown = apply_matched_terms(line_item, [term])

    assert expected == 600.0


def test_apply_matched_terms_with_no_price_term_falls_back_to_billed():
    """Linking only a discount/escalator gives no base price to compute
    from — expected falls back to the billed amount (delta 0, no case),
    same as the automatic path."""
    discount = make_term(TermType.discount, 10.0, "percent", source_clause_text="Loyalty discount")
    line_item = {"description": "Enterprise AI License", "quantity": 1, "unit_price": 400.0, "amount": 400.0}

    expected, breakdown = apply_matched_terms(line_item, [discount])

    assert expected == 400.0
    assert breakdown == []
