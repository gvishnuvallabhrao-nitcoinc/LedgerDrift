import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.invoice import SourceSystem


class InvoiceLineItem(BaseModel):
    description: str
    quantity: float = 1.0
    unit_price: float
    amount: float


class InvoiceOut(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    source_system: SourceSystem
    invoice_date: str
    currency: str | None
    line_items: list[dict]
    raw_payload: dict
    source_file: str | None
    created_at: datetime

    class Config:
        from_attributes = True
