"""Item 3 (audit trail): the *_details builders are what make the trail
worth having — specific values at time of action, not just "an action
happened". These tests pin the exact keys the trail promises to capture,
most importantly that adjust records BOTH the AI's original delta and the
human's override.
"""
import uuid

from app.models.contract_term import ContractTerm, ReviewStatus, TermType
from app.models.recovery_case import CaseStatus, RecoveryCase
from app.services.audit import (
    case_adjust_details,
    case_confirm_details,
    case_dismiss_details,
    manual_match_details,
    term_review_details,
)


def make_term(confidence: float = 0.74) -> ContractTerm:
    return ContractTerm(
        id=uuid.uuid4(),
        contract_id=uuid.uuid4(),
        term_type=TermType.price,
        value=200.0,
        unit="usd",
        effective_date="2026-01-01",
        confidence_score=confidence,
        source_clause_text="$200 per seat",
        source_location="p1",
        review_status=ReviewStatus.pending_review,
        sanity_checks={},
    )


def make_case(delta: float = 2400.0) -> RecoveryCase:
    return RecoveryCase(
        id=uuid.uuid4(),
        org_id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        contract_term_id=uuid.uuid4(),
        invoice_id=uuid.uuid4(),
        expected_amount=14400.0,
        billed_amount=12000.0,
        delta_amount=delta,
        confidence_score=0.92,
        status=CaseStatus.open,
        evidence={},
    )


def test_term_review_captures_confidence_at_time_of_action():
    details = term_review_details(make_term(confidence=0.74))
    assert details["confidence_score"] == 0.74
    assert details["term_type"] == "price"
    assert details["value"] == 200.0
    assert "corrected_value" not in details


def test_term_review_records_a_correction_when_one_was_made():
    details = term_review_details(make_term(), corrected_value=180.0)
    assert details["corrected_value"] == 180.0
    # The value the AI extracted stays alongside the correction.
    assert details["value"] == 200.0


def test_adjust_captures_both_original_and_adjusted_delta():
    """The single most important detail in the whole trail: what the AI
    computed AND what the human overrode it with — 'adjusted' alone would
    prove nothing later."""
    case = make_case(delta=2400.0)
    details = case_adjust_details(2400.0, 2000.0, case)
    assert details["original_delta_amount"] == 2400.0
    assert details["adjusted_delta_amount"] == 2000.0
    assert details["expected_amount"] == 14400.0
    assert details["billed_amount"] == 12000.0


def test_dismiss_captures_the_reason_code():
    details = case_dismiss_details(make_case(), "not_a_leak")
    assert details["dismiss_reason"] == "not_a_leak"
    assert details["delta_amount"] == 2400.0


def test_confirm_captures_the_numbers_confirmed():
    details = case_confirm_details(make_case())
    assert details == {
        "delta_amount": 2400.0,
        "expected_amount": 14400.0,
        "billed_amount": 12000.0,
    }


def test_manual_match_details_keep_the_raw_link_reference():
    mm_id, inv_id, term_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    details = manual_match_details(
        manual_match_id=mm_id,
        invoice_id=inv_id,
        line_index=2,
        contract_term_id=term_id,
        expected_amount=200.0,
        billed_amount=150.0,
        delta_amount=50.0,
        case_created=True,
    )
    assert details["manual_match_id"] == str(mm_id)
    assert details["invoice_id"] == str(inv_id)
    assert details["line_index"] == 2
    assert details["contract_term_id"] == str(term_id)
    assert details["case_created"] is True
