import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, get_current_user
from app.db.session import get_db
from app.models.contract import Contract
from app.models.contract_term import ContractTerm
from app.models.customer import Customer
from app.models.invoice import Invoice
from app.models.manual_match import ManualMatch
from app.models.reconciliation_run import ReconciliationRun
from app.models.recovery_case import CaseStatus, MatchSource, RecoveryCase
from app.services.audit import manual_match_details, record_audit
from app.services.reconciliation import (
    DELTA_THRESHOLD,
    apply_matched_terms,
    detect_currency_mismatch,
    find_unmatched_line_items,
)
from app.workers.tasks import run_reconciliation_for_customer

router = APIRouter(prefix="/reconciliation", tags=["reconciliation"])


class RunRequest(BaseModel):
    customer_id: uuid.UUID


class RunOut(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    status: str
    cases_created: int
    error: str
    created_at: datetime

    class Config:
        from_attributes = True


@router.post("/run", response_model=dict)
def trigger_reconciliation(
    payload: RunRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Phase 4: kicked off on-demand here; the same task also runs on the
    daily Celery beat schedule (app/workers/celery_app.py)."""
    task = run_reconciliation_for_customer.delay(str(current_user.org_id), str(payload.customer_id))
    return {"task_id": task.id, "status": "queued"}


@router.get("/runs", response_model=list[RunOut])
def list_runs(
    customer_id: uuid.UUID | None = None,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(ReconciliationRun).filter(ReconciliationRun.org_id == current_user.org_id)
    if customer_id is not None:
        query = query.filter(ReconciliationRun.customer_id == customer_id)
    return query.order_by(ReconciliationRun.created_at.desc()).limit(20).all()


class UnmatchedLineOut(BaseModel):
    invoice_id: uuid.UUID
    invoice_date: str
    source_system: str
    line_index: int
    description: str
    quantity: float
    unit_price: float
    amount: float


class ManualMatchRequest(BaseModel):
    invoice_id: uuid.UUID
    line_index: int
    contract_term_id: uuid.UUID


class ManualMatchOut(BaseModel):
    manual_match_id: uuid.UUID
    recovery_case_id: uuid.UUID | None
    expected_amount: float
    billed_amount: float
    delta_amount: float
    case_created: bool
    message: str


def _customer_eligible_terms(db: Session, org_id: uuid.UUID, customer_id: uuid.UUID) -> list[ContractTerm]:
    terms = (
        db.query(ContractTerm)
        .join(Contract, ContractTerm.contract_id == Contract.id)
        .filter(Contract.org_id == org_id, Contract.customer_id == customer_id)
        .all()
    )
    return [t for t in terms if t.is_eligible_for_reconciliation]


@router.get("/unmatched-lines", response_model=list[UnmatchedLineOut])
def list_unmatched_lines(
    customer_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The automatic matcher's silent false negatives: every invoice line
    for this customer that matches zero approved contract terms. Computed
    on the fly against the current entitlement graph (not persisted per
    run), so approving a new term immediately drops its now-matching lines
    from this list. Lines a human already manually linked are excluded —
    they're handled, and a manual link never changes what the automatic
    matcher sees, so they'd otherwise sit here forever."""
    customer = db.query(Customer).filter(
        Customer.id == customer_id, Customer.org_id == current_user.org_id
    ).first()
    if customer is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Customer not found")

    eligible_terms = _customer_eligible_terms(db, current_user.org_id, customer_id)
    invoices = db.query(Invoice).filter(
        Invoice.org_id == current_user.org_id, Invoice.customer_id == customer_id
    ).all()
    already_linked = {
        (str(m.invoice_id), m.line_index)
        for m in db.query(ManualMatch).filter(ManualMatch.customer_id == customer_id).all()
    }
    return find_unmatched_line_items(invoices, eligible_terms, already_linked)


@router.post("/manual-match", response_model=ManualMatchOut)
def create_manual_match(
    payload: ManualMatchRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """A human asserts that an unmatched invoice line belongs to a specific
    contract term. Always records the link itself (manual_matches — each row
    is a labeled training example for improving the matcher later, whether
    or not there was a leak), and creates a recovery case through the same
    arithmetic/evidence path as an automatic match when the linked term
    reveals a discrepancy. The case is marked match_source=manual."""
    invoice = db.get(Invoice, payload.invoice_id)
    if invoice is None or invoice.org_id != current_user.org_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invoice not found")

    term = (
        db.query(ContractTerm)
        .join(Contract, ContractTerm.contract_id == Contract.id)
        .filter(ContractTerm.id == payload.contract_term_id, Contract.org_id == current_user.org_id)
        .first()
    )
    if term is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contract term not found")
    if term.contract.customer_id != invoice.customer_id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Contract term and invoice belong to different customers — a manual link must stay "
            "within one customer.",
        )
    if not term.is_eligible_for_reconciliation:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Contract term is not approved — approve it in the Verification queue first.",
        )
    if not 0 <= payload.line_index < len(invoice.line_items):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "line_index is out of range for this invoice")

    existing_link = (
        db.query(ManualMatch)
        .filter(
            ManualMatch.invoice_id == invoice.id,
            ManualMatch.line_index == payload.line_index,
            ManualMatch.contract_term_id == term.id,
        )
        .first()
    )
    if existing_link is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This line is already linked to that term.")

    # recovery_cases is unique on (contract_term_id, invoice_id) — that's
    # what makes automatic reconciliation idempotent. A manual link against
    # a term/invoice pair that already has a case can't create a second one;
    # surface that instead of silently overwriting a case that may already
    # carry a human decision.
    existing_case = (
        db.query(RecoveryCase)
        .filter(RecoveryCase.contract_term_id == term.id, RecoveryCase.invoice_id == invoice.id)
        .first()
    )
    if existing_case is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"A recovery case already exists for this term and invoice (status: {existing_case.status.value}) "
            "— review that case instead of creating a manual link.",
        )

    line_item = invoice.line_items[payload.line_index]
    expected, calculation_breakdown = apply_matched_terms(line_item, [term])
    billed = float(line_item.get("amount", 0.0))
    delta = round(expected - billed, 2)

    # Currency guard (item 4): same refusal as automatic reconciliation — a
    # human asserting "these belong together" doesn't make USD-minus-INR
    # arithmetic meaningful. The link is still stored (it's real training
    # data either way); the case is flagged and routed to manual review
    # with no computed amounts.
    mismatch = detect_currency_mismatch(invoice.currency, [term])
    if mismatch is not None:
        expected = 0.0
        delta = 0.0
        calculation_breakdown = []

    manual_match = ManualMatch(
        org_id=current_user.org_id,
        customer_id=invoice.customer_id,
        invoice_id=invoice.id,
        line_index=payload.line_index,
        line_item=line_item,
        contract_term_id=term.id,
        linked_by=current_user.user_id,
    )
    db.add(manual_match)
    db.flush()

    case = None
    # Same discrepancy threshold as automatic reconciliation: a link whose
    # expected equals billed is still stored as training data, but there's
    # no leak to open a case for. A currency mismatch always opens a
    # (flagged, zero-amount) case — that's the whole point of the guard.
    if mismatch is not None or abs(delta) >= DELTA_THRESHOLD:
        evidence = {
            "clause_text": term.source_clause_text,
            "source_location": term.source_location,
            "invoice_line_refs": [line_item],
            "matched_term_ids": [str(term.id)],
            "calculation_breakdown": calculation_breakdown,
        }
        if mismatch is not None:
            evidence["currency_mismatch"] = True
            evidence["currency_mismatch_details"] = mismatch
        case = RecoveryCase(
            org_id=current_user.org_id,
            customer_id=invoice.customer_id,
            contract_term_id=term.id,
            invoice_id=invoice.id,
            expected_amount=expected,
            billed_amount=billed,
            delta_amount=delta,
            confidence_score=float(term.confidence_score),
            status=CaseStatus.in_review if mismatch is not None else CaseStatus.open,
            match_source=MatchSource.manual,
            evidence=evidence,
        )
        db.add(case)
        db.flush()
        manual_match.recovery_case_id = case.id

    # When the link produced a case, anchor the audit entry to the case so
    # it shows up in that case's Activity view; a zero-delta link (no case)
    # anchors to the manual_match row itself. Either way the details carry
    # both ids.
    record_audit(
        db,
        org_id=current_user.org_id,
        actor_user_id=current_user.user_id,
        action="manual_match_created",
        entity_type="recovery_case" if case is not None else "manual_match",
        entity_id=case.id if case is not None else manual_match.id,
        details=manual_match_details(
            manual_match_id=manual_match.id,
            invoice_id=invoice.id,
            line_index=payload.line_index,
            contract_term_id=term.id,
            expected_amount=expected,
            billed_amount=billed,
            delta_amount=delta,
            case_created=case is not None,
        ),
    )

    db.commit()
    db.refresh(manual_match)

    return ManualMatchOut(
        manual_match_id=manual_match.id,
        recovery_case_id=case.id if case is not None else None,
        expected_amount=expected,
        billed_amount=billed,
        delta_amount=delta,
        case_created=case is not None,
        message=(
            (
                f"Link saved — but the term is denominated in {'/'.join(mismatch['term_currencies'])} "
                f"while this invoice is in {mismatch['invoice_currency']}, so no amounts were compared. "
                "A flagged case was routed to manual review."
            )
            if mismatch is not None
            else "Link saved — a recovery case was opened in the Finance Review Queue."
            if case is not None
            else "Link saved — expected matches billed, so no case was opened. "
            "The link is kept as matcher training data."
        ),
    )
