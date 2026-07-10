import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.recovery_case import CaseStatus, DismissReason, MatchSource


class RecoveryCaseOut(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    contract_term_id: uuid.UUID
    invoice_id: uuid.UUID
    expected_amount: float
    billed_amount: float
    delta_amount: float
    confidence_score: float
    status: CaseStatus
    match_source: MatchSource
    dismiss_reason: DismissReason | None
    evidence: dict
    created_at: datetime

    class Config:
        from_attributes = True


class RecoveryCaseActionRequest(BaseModel):
    action: str  # "confirm" | "adjust" | "dismiss"
    adjusted_amount: float | None = None
    dismiss_reason: DismissReason | None = None
