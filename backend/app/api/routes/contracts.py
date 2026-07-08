import uuid

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, get_current_user
from app.db.session import get_db
from app.models.contract import Contract
from app.models.contract_term import ContractTerm, ReviewStatus
from app.schemas.contract import ContractOut, ContractTermOut, ContractTermReviewRequest
from app.services import storage
from app.workers.tasks import process_contract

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


@router.get("/terms/pending-review", response_model=list[ContractTermOut])
def list_pending_review_terms(current_user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    return (
        db.query(ContractTerm)
        .join(Contract, ContractTerm.contract_id == Contract.id)
        .filter(Contract.org_id == current_user.org_id, ContractTerm.review_status == ReviewStatus.pending_review)
        .all()
    )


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
        if payload.corrected_value is not None:
            term.value = payload.corrected_value
        term.review_status = ReviewStatus.approved
    elif payload.action == "reject":
        term.review_status = ReviewStatus.rejected
    else:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "action must be 'approve' or 'reject'")

    db.commit()
    db.refresh(term)
    return term


def _get_org_contract(db: Session, contract_id: uuid.UUID, org_id: uuid.UUID) -> Contract:
    contract = db.get(Contract, contract_id)
    if contract is None or contract.org_id != org_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contract not found")
    return contract
