import uuid

from app.models.recovery_case import CaseStatus, RecoveryCase
from app.services.scoring import rank_cases


def make_case(delta: float, confidence: float) -> RecoveryCase:
    return RecoveryCase(
        id=uuid.uuid4(),
        org_id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        contract_term_id=uuid.uuid4(),
        invoice_id=uuid.uuid4(),
        expected_amount=delta,
        billed_amount=0.0,
        delta_amount=delta,
        confidence_score=confidence,
        status=CaseStatus.open,
        evidence={},
    )


def test_rank_cases_prioritizes_high_impact_high_confidence():
    small = make_case(delta=10.0, confidence=0.5)
    big = make_case(delta=50_000.0, confidence=0.9)
    medium = make_case(delta=500.0, confidence=0.95)

    ranked = rank_cases([small, big, medium])

    assert ranked[0][0] is big
    assert ranked[-1][0] is small


def test_rank_cases_handles_single_case():
    only = make_case(delta=100.0, confidence=0.8)
    ranked = rank_cases([only])
    assert ranked == [(only, ranked[0][1])]


def test_rank_cases_handles_empty_list():
    assert rank_cases([]) == []
