import uuid

from app.db.session import SessionLocal
from app.models.contract import Contract
from app.models.customer import Customer
from app.services import document_text, reconciliation, storage
from app.services.pipeline import run_extraction_pipeline
from app.workers.celery_app import celery_app


@celery_app.task(name="app.workers.tasks.process_contract")
def process_contract(contract_id: str) -> None:
    """Phase 2: run a just-uploaded contract through extraction + verification."""
    db = SessionLocal()
    try:
        contract = db.get(Contract, uuid.UUID(contract_id))
        if contract is None:
            return
        file_bytes = storage.read_upload(contract.source_file)
        text = document_text.extract_text(contract.source_file, file_bytes)
        run_extraction_pipeline(db, contract, text)
    finally:
        db.close()


@celery_app.task(name="app.workers.tasks.run_reconciliation_for_customer")
def run_reconciliation_for_customer(org_id: str, customer_id: str) -> str:
    db = SessionLocal()
    try:
        run = reconciliation.run_reconciliation(db, uuid.UUID(org_id), uuid.UUID(customer_id))
        return str(run.id)
    finally:
        db.close()


@celery_app.task(name="app.workers.tasks.run_reconciliation_for_all_customers")
def run_reconciliation_for_all_customers() -> int:
    """Scheduled daily reconciliation sweep (Phase 4)."""
    db = SessionLocal()
    try:
        customers = db.query(Customer).all()
        for customer in customers:
            reconciliation.run_reconciliation(db, customer.org_id, customer.id)
        return len(customers)
    finally:
        db.close()
