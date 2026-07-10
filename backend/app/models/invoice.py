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
    xero = "xero"
    netsuite = "netsuite"
    sap = "sap"


class Invoice(Base, UUIDPk, TimestampMixin):
    __tablename__ = "invoices"

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id"))
    customer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("customers.id"))
    source_system: Mapped[SourceSystem] = mapped_column(Enum(SourceSystem, name="source_system"))

    invoice_date: Mapped[str] = mapped_column(String(32))
    # ISO currency code the invoice is denominated in. Xero sync sets it
    # from the invoice's real CurrencyCode; CSV uploads inherit the
    # customer's currency (a CSV has no currency column). Nullable: when a
    # source genuinely doesn't say, honesty is None — the reconciliation
    # currency guard treats unknown as "cannot claim a mismatch", never
    # guesses. Existing rows were backfilled in migration 0009 from
    # raw_payload CurrencyCode (Xero) or the customer's currency.
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # [{"description": str, "amount": float, "quantity": float, "unit_price": float}, ...]
    line_items: Mapped[list] = mapped_column(JSONB)
    raw_payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    # Only set for CSV uploads (storage.save_upload() path) — Xero-synced
    # invoices have no uploaded file; their original data is raw_payload.
    source_file: Mapped[str | None] = mapped_column(String, nullable=True)
