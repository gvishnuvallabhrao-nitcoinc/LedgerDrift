"""Audit-trail recording (roadmap item 3).

record_audit() adds the row; the caller commits (so the audit entry and the
action it describes land in the same transaction — an action that fails to
commit must not leave a phantom audit row, and vice versa).

The *_details() builders are pure functions so the exact shape of what gets
captured is unit-testable: the whole point of the trail is that specific
values (the confidence a term was approved at, the AI's original delta vs.
the human's adjusted one, the dismiss reason) are reconstructable later —
"a row was written" alone proves nothing.
"""
import uuid

from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.contract_term import ContractTerm
from app.models.recovery_case import RecoveryCase


def record_audit(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID,
    details: dict,
) -> AuditLog:
    entry = AuditLog(
        org_id=org_id,
        actor_user_id=actor_user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details,
    )
    db.add(entry)
    return entry


def term_review_details(term: ContractTerm, corrected_value: float | None = None) -> dict:
    """Captures the state a reviewer saw when approving/rejecting: most
    importantly the confidence score at time of action — the score can't
    change today, but the whole point of an audit trail is not depending
    on that staying true."""
    details = {
        "confidence_score": float(term.confidence_score),
        "term_type": term.term_type.value,
        "value": float(term.value),
        "unit": term.unit,
    }
    if corrected_value is not None:
        details["corrected_value"] = float(corrected_value)
    return details


def case_confirm_details(case: RecoveryCase) -> dict:
    return {
        "delta_amount": float(case.delta_amount),
        "expected_amount": float(case.expected_amount),
        "billed_amount": float(case.billed_amount),
    }


def case_adjust_details(original_delta: float, adjusted_delta: float, case: RecoveryCase) -> dict:
    """Both numbers, explicitly: this is the detail that turns "we log
    actions" into "we can reconstruct exactly what a human overrode" —
    original_delta must be captured BEFORE the mutation, since adjust
    overwrites delta_amount in place."""
    return {
        "original_delta_amount": float(original_delta),
        "adjusted_delta_amount": float(adjusted_delta),
        "expected_amount": float(case.expected_amount),
        "billed_amount": float(case.billed_amount),
    }


def case_dismiss_details(case: RecoveryCase, dismiss_reason: str) -> dict:
    return {
        "delta_amount": float(case.delta_amount),
        "dismiss_reason": dismiss_reason,
    }


def manual_match_details(
    *,
    manual_match_id: uuid.UUID,
    invoice_id: uuid.UUID,
    line_index: int,
    contract_term_id: uuid.UUID,
    expected_amount: float,
    billed_amount: float,
    delta_amount: float,
    case_created: bool,
) -> dict:
    return {
        "manual_match_id": str(manual_match_id),
        "invoice_id": str(invoice_id),
        "line_index": line_index,
        "contract_term_id": str(contract_term_id),
        "expected_amount": expected_amount,
        "billed_amount": billed_amount,
        "delta_amount": delta_amount,
        "case_created": case_created,
    }
