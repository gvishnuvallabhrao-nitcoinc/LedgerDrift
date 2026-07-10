import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, get_current_user
from app.db.session import get_db
from app.models.audit_log import AuditLog
from app.models.recovery_case import CaseStatus, RecoveryCase
from app.models.user import User
from app.schemas.recovery_case import RecoveryCaseActionRequest, RecoveryCaseOut
from app.services.audit import (
    case_adjust_details,
    case_confirm_details,
    case_dismiss_details,
    record_audit,
)
from app.services.scoring import rank_cases

router = APIRouter(prefix="/cases", tags=["cases"])

# This is the Finance Review Queue (Improved_Version.md Section 5.1) — the
# *second*, separate gate. It only ever sees cases built from contract terms
# that already cleared the Verification Queue's data-quality gate
# (app/api/routes/contracts.py::review_contract_term). Confirm/adjust/dismiss
# here is a business judgment ("is this worth pursuing?"), not a check on
# whether the extraction was correct — that question was already answered
# upstream. Do not let the two gates collapse into one.


@router.get("", response_model=list[RecoveryCaseOut])
def list_cases(
    status_filter: CaseStatus | None = None,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Dollar-ranked queue view for Finance users (Phase 4)."""
    query = db.query(RecoveryCase).filter(RecoveryCase.org_id == current_user.org_id)
    if status_filter is not None:
        query = query.filter(RecoveryCase.status == status_filter)

    ranked = rank_cases(query.all())
    return [case for case, _score in ranked]


@router.get("/{case_id}", response_model=RecoveryCaseOut)
def get_case(case_id: uuid.UUID, current_user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    case = _get_org_case(db, case_id, current_user.org_id)
    return case


@router.post("/{case_id}/action", response_model=RecoveryCaseOut)
def act_on_case(
    case_id: uuid.UUID,
    payload: RecoveryCaseActionRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Confirm / adjust / dismiss — the Finance review console action (Phase 4)."""
    case = _get_org_case(db, case_id, current_user.org_id)

    if payload.action == "confirm":
        case.status = CaseStatus.resolved
        record_audit(
            db,
            org_id=current_user.org_id,
            actor_user_id=current_user.user_id,
            action="case_confirmed",
            entity_type="recovery_case",
            entity_id=case.id,
            details=case_confirm_details(case),
        )
    elif payload.action == "adjust":
        if payload.adjusted_amount is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "adjusted_amount is required for 'adjust'")
        # Capture the AI-computed delta BEFORE overwriting it — after the
        # next line it's gone from the case row, and the audit trail is the
        # only place the override stays reconstructable.
        original_delta = float(case.delta_amount)
        case.delta_amount = payload.adjusted_amount
        case.status = CaseStatus.resolved
        record_audit(
            db,
            org_id=current_user.org_id,
            actor_user_id=current_user.user_id,
            action="case_adjusted",
            entity_type="recovery_case",
            entity_id=case.id,
            details=case_adjust_details(original_delta, float(payload.adjusted_amount), case),
        )
    elif payload.action == "dismiss":
        if payload.dismiss_reason is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "dismiss_reason is required for 'dismiss'")
        case.status = CaseStatus.dismissed
        case.dismiss_reason = payload.dismiss_reason
        record_audit(
            db,
            org_id=current_user.org_id,
            actor_user_id=current_user.user_id,
            action="case_dismissed",
            entity_type="recovery_case",
            entity_id=case.id,
            details=case_dismiss_details(case, payload.dismiss_reason.value),
        )
    else:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "action must be 'confirm', 'adjust', or 'dismiss'")

    db.commit()
    db.refresh(case)
    return case


class AuditEntryOut(BaseModel):
    id: uuid.UUID
    action: str
    entity_type: str
    actor_email: str
    details: dict
    created_at: str


@router.get("/{case_id}/activity", response_model=list[AuditEntryOut])
def get_case_activity(
    case_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Chronological, read-only audit trail for one case — includes entries
    for the case itself AND for its underlying contract term (the Gate-1
    approval that let the term into reconciliation is part of this case's
    story). There is deliberately no write/update/delete counterpart:
    audit_log is append-only, written only as a side effect of the actions
    it records."""
    case = _get_org_case(db, case_id, current_user.org_id)
    rows = (
        db.query(AuditLog, User.email)
        .join(User, AuditLog.actor_user_id == User.id)
        .filter(
            AuditLog.org_id == current_user.org_id,
            AuditLog.entity_id.in_([case.id, case.contract_term_id]),
        )
        .order_by(AuditLog.created_at.asc())
        .all()
    )
    return [
        AuditEntryOut(
            id=entry.id,
            action=entry.action,
            entity_type=entry.entity_type,
            actor_email=email,
            details=entry.details,
            created_at=entry.created_at.isoformat(),
        )
        for entry, email in rows
    ]


def _get_org_case(db: Session, case_id: uuid.UUID, org_id: uuid.UUID) -> RecoveryCase:
    case = db.get(RecoveryCase, case_id)
    if case is None or case.org_id != org_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recovery case not found")
    return case
