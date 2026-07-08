import uuid

from sqlalchemy import ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPk


class Customer(Base, UUIDPk, TimestampMixin):
    """The end customer being billed — referenced by both contracts and invoices."""

    __tablename__ = "customers"

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id"))
    name: Mapped[str]
    currency: Mapped[str] = mapped_column(default="USD")
