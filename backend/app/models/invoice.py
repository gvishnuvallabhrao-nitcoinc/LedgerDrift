import enum
import uuid

from sqlalchemy import Enum, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPk


class SourceSystem(str, enum.Enum):
    csv = "csv"
    quickbooks = "quickbooks"
    salesforce = "salesforce"
    hubspot = "hubspot"
    netsuite = "netsuite"
    sap = "sap"


class Invoice(Base, UUIDPk, TimestampMixin):
    __tablename__ = "invoices"

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id"))
    customer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("customers.id"))
    source_system: Mapped[SourceSystem] = mapped_column(Enum(SourceSystem, name="source_system"))

    invoice_date: Mapped[str] = mapped_column(String(32))
    # [{"description": str, "amount": float, "quantity": float, "unit_price": float}, ...]
    line_items: Mapped[list] = mapped_column(JSONB)
    raw_payload: Mapped[dict] = mapped_column(JSONB, default=dict)
