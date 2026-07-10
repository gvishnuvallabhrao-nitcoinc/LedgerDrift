import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.contract import ContractStatus
from app.models.contract_term import ReviewStatus, TermType


class ContractOut(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    source_file: str
    status: ContractStatus
    created_at: datetime

    class Config:
        from_attributes = True


class ContractTermOut(BaseModel):
    id: uuid.UUID
    contract_id: uuid.UUID
    term_type: TermType
    value: float
    unit: str
    effective_date: str | None
    no_expiration: bool
    confidence_score: float
    source_clause_text: str
    product_name: str | None
    source_location: str
    review_status: ReviewStatus
    sanity_checks: dict

    class Config:
        from_attributes = True


class ContractTermReviewRequest(BaseModel):
    """Human review action on a low-confidence extracted term (Section 5, step 4)."""

    action: str  # "approve" | "reject"
    corrected_value: float | None = None
