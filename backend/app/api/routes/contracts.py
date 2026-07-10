import uuid
from pathlib import Path as FSPath

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, get_current_user
from app.db.session import get_db
from app.models.contract import Contract
from app.models.contract_term import ContractTerm, ReviewStatus
from app.schemas.contract import ContractOut, ContractTermOut, ContractTermReviewRequest
from app.services import storage
from app.services.audit import record_audit, term_review_details
from app.workers.tasks import process_contract, run_reconciliation_for_customer

router = APIRouter(prefix="/contracts", tags=["contracts"])


@router.post("/upload", response_model=ContractOut)
async def upload_contract(
    customer_id: uuid.UUID,
    file: UploadFile,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    file_bytes = await file.read()
    stored_path = storage.save_upload(file_bytes, file.filename)

    contract = Contract(org_id=current_user.org_id, customer_id=customer_id, source_file=stored_path)
    db.add(contract)
    db.commit()
    db.refresh(contract)

    process_contract.delay(str(contract.id))
    return contract


@router.get("", response_model=list[ContractOut])
def list_contracts(current_user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.query(Contract).filter(Contract.org_id == current_user.org_id).all()


@router.get("/{contract_id}", response_model=ContractOut)
def get_contract(contract_id: uuid.UUID, current_user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    contract = _get_org_contract(db, contract_id, current_user.org_id)
    return contract


@router.get("/{contract_id}/terms", response_model=list[ContractTermOut])
def list_contract_terms(contract_id: uuid.UUID, current_user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    _get_org_contract(db, contract_id, current_user.org_id)
    return db.query(ContractTerm).filter(ContractTerm.contract_id == contract_id).all()


@router.get("/{contract_id}/file")
def get_contract_file(
    contract_id: uuid.UUID, current_user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Serves the original uploaded contract file so a reviewer can check an
    extracted clause against the real document instead of trusting the
    quoted text on faith — previously there was no way to see the source at
    all once a contract was uploaded."""
    contract = _get_org_contract(db, contract_id, current_user.org_id)
    file_bytes = storage.read_upload(contract.source_file)

    stored_name = FSPath(contract.source_file).name
    # storage.save_upload() prefixes with "<uuid>_" to avoid collisions;
    # strip it back off for a filename a human would recognize.
    original_name = stored_name.split("_", 1)[1] if "_" in stored_name else stored_name
    media_type = "application/pdf" if original_name.lower().endswith(".pdf") else "text/plain"

    return Response(
        content=file_bytes,
        media_type=media_type,
        headers={"Content-Disposition": f'inline; filename="{original_name}"'},
    )


@router.get("/terms/pending-review", response_model=list[ContractTermOut])
def list_pending_review_terms(current_user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    return (
        db.query(ContractTerm)
        .join(Contract, ContractTerm.contract_id == Contract.id)
        .filter(Contract.org_id == current_user.org_id, ContractTerm.review_status == ReviewStatus.pending_review)
        .all()
    )


@router.get("/terms/approved", response_model=list[ContractTermOut])
def list_approved_terms(
    customer_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """All reconciliation-eligible (approved or auto-approved) terms for one
    customer — the link-target list for the Unmatched lines view. Declared
    before /terms/{term_id} for the route-ordering reason documented there."""
    return (
        db.query(ContractTerm)
        .join(Contract, ContractTerm.contract_id == Contract.id)
        .filter(
            Contract.org_id == current_user.org_id,
            Contract.customer_id == customer_id,
            ContractTerm.review_status.in_([ReviewStatus.auto_approved, ReviewStatus.approved]),
        )
        .all()
    )


@router.get("/terms/{term_id}", response_model=ContractTermOut)
def get_contract_term(
    term_id: uuid.UUID, current_user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Declared after /terms/pending-review on purpose: FastAPI/Starlette
    tries routes in declaration order and only advances past a candidate
    match when its path-param type coercion fails, so this param route must
    come after the literal one or a request for /terms/pending-review would
    match here first, try to parse "pending-review" as a UUID, and 422."""
    term = (
        db.query(ContractTerm)
        .join(Contract, ContractTerm.contract_id == Contract.id)
        .filter(ContractTerm.id == term_id, Contract.org_id == current_user.org_id)
        .first()
    )
    if term is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contract term not found")
    return term


@router.post("/terms/{term_id}/review", response_model=ContractTermOut)
def review_contract_term(
    term_id: uuid.UUID,
    payload: ContractTermReviewRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """This is the Verification Queue — the *first* gate (Improved_Version.md
    Section 5), owned by contract ops. It asks "is this extraction probably
    correct?", not "should Finance pursue this?" (that's the separate,
    downstream Finance Review Queue in app/api/routes/cases.py). A human
    must approve a low-confidence term here before it can ever become
    eligible for reconciliation."""
    term = (
        db.query(ContractTerm)
        .join(Contract, ContractTerm.contract_id == Contract.id)
        .filter(ContractTerm.id == term_id, Contract.org_id == current_user.org_id)
        .first()
    )
    if term is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contract term not found")

    if payload.action == "approve":
        # Audit details capture the confidence the reviewer saw, before any
        # correction is applied to the term.
        details = term_review_details(term, corrected_value=payload.corrected_value)
        if payload.corrected_value is not None:
            term.value = payload.corrected_value
        term.review_status = ReviewStatus.approved
        record_audit(
            db,
            org_id=current_user.org_id,
            actor_user_id=current_user.user_id,
            action="term_approved",
            entity_type="contract_term",
            entity_id=term.id,
            details=details,
        )
    elif payload.action == "reject":
        term.review_status = ReviewStatus.rejected
        record_audit(
            db,
            org_id=current_user.org_id,
            actor_user_id=current_user.user_id,
            action="term_rejected",
            entity_type="contract_term",
            entity_id=term.id,
            details=term_review_details(term),
        )
    else:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "action must be 'approve' or 'reject'")

    db.commit()
    db.refresh(term)

    # Approving only makes a term *eligible* for reconciliation — nothing
    # else in the pipeline was reacting to that, so approved terms sat
    # invisible until the daily Celery beat run caught them (found live:
    # approved a term, checked the Finance Review Queue, no case there —
    # zero reconciliation runs had ever fired for that customer).
    # Rejecting fires it too: run_reconciliation also removes still-open
    # cases whose term is no longer eligible (found live: retiring a
    # mistaken contract by rejecting its terms left its cases orphaned in
    # the Finance Review Queue until the next manual/beat run).
    # Reconciliation is idempotent (unique constraint on
    # contract_term_id+invoice_id in recovery_cases), so firing it on every
    # review action is safe even if a run is already in flight or one runs
    # later on the beat schedule.
    contract = db.get(Contract, term.contract_id)
    run_reconciliation_for_customer.delay(str(current_user.org_id), str(contract.customer_id))

    return term


def _get_org_contract(db: Session, contract_id: uuid.UUID, org_id: uuid.UUID) -> Contract:
    contract = db.get(Contract, contract_id)
    if contract is None or contract.org_id != org_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contract not found")
    return contract
