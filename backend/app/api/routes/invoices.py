import uuid

from fastapi import APIRouter, Depends, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, get_current_user
from app.db.session import get_db
from app.models.invoice import Invoice, SourceSystem
from app.schemas.invoice import InvoiceOut
from app.services.connectors.csv_connector import CSVConnector

router = APIRouter(prefix="/invoices", tags=["invoices"])


@router.post("/upload", response_model=list[InvoiceOut])
async def upload_invoices_csv(
    customer_id: uuid.UUID,
    file: UploadFile,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Phase 1: CSV upload is the fastest path to a working demo — see Section 7."""
    file_bytes = await file.read()
    normalized = CSVConnector().fetch_invoices(file_bytes)

    invoices = []
    for entry in normalized:
        invoice = Invoice(
            org_id=current_user.org_id,
            customer_id=customer_id,
            source_system=SourceSystem.csv,
            invoice_date=entry["invoice_date"],
            line_items=entry["line_items"],
            raw_payload=entry["raw_payload"],
        )
        db.add(invoice)
        invoices.append(invoice)

    db.commit()
    for invoice in invoices:
        db.refresh(invoice)
    return invoices


@router.get("", response_model=list[InvoiceOut])
def list_invoices(current_user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.query(Invoice).filter(Invoice.org_id == current_user.org_id).all()
