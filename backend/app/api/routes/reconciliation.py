import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, get_current_user
from app.db.session import get_db
from app.models.reconciliation_run import ReconciliationRun
from app.workers.tasks import run_reconciliation_for_customer

router = APIRouter(prefix="/reconciliation", tags=["reconciliation"])


class RunRequest(BaseModel):
    customer_id: uuid.UUID


class RunOut(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    status: str
    cases_created: int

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
def list_runs(current_user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    return (
        db.query(ReconciliationRun)
        .filter(ReconciliationRun.org_id == current_user.org_id)
        .order_by(ReconciliationRun.created_at.desc())
        .all()
    )
