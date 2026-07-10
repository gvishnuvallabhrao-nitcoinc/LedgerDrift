import uuid

from sqlalchemy import ForeignKey, Integer, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPk


class ManualMatch(Base, UUIDPk, TimestampMixin):
    """A human-asserted link between one invoice line item and one contract
    term, made from the Unmatched lines view when the automatic keyword
    matcher found nothing (its honest limitation: a clause and a line item
    that share no vocabulary can never auto-match — see reconciliation.py's
    _matches).

    Deliberately kept as its own record rather than only creating the
    resulting recovery case: each row is a self-contained labeled example
    ("this line item ↔ this term, said a human") for later training a better
    matcher. line_item is a full snapshot of the linked line dict, not just
    an index, so the training row survives even if the parent invoice's
    line_items ever change. linked_at is created_at (TimestampMixin).
    """

    __tablename__ = "manual_matches"
    __table_args__ = (
        # The same line can't be linked to the same term twice; it CAN be
        # linked to a second, different term (e.g. a price and a discount
        # both apply to one line).
        UniqueConstraint("invoice_id", "line_index", "contract_term_id", name="uq_manual_match_line_term"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id"))
    customer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("customers.id"))
    invoice_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("invoices.id"))
    # Position of the linked line within invoice.line_items at link time —
    # line items have no IDs of their own (a plain JSONB array), which is
    # also why the full snapshot below exists.
    line_index: Mapped[int] = mapped_column(Integer)
    line_item: Mapped[dict] = mapped_column(JSONB)
    contract_term_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("contract_terms.id"))
    linked_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    # The case this link produced, if the linked term actually revealed a
    # discrepancy — null when expected == billed (the link is still worth
    # keeping as training data even when there's no leak).
    recovery_case_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("recovery_cases.id"), nullable=True
    )
