import uuid
from datetime import datetime

from pydantic import BaseModel


class CustomerCreate(BaseModel):
    name: str
    currency: str = "USD"


class CustomerOut(BaseModel):
    id: uuid.UUID
    name: str
    currency: str
    created_at: datetime

    class Config:
        from_attributes = True
