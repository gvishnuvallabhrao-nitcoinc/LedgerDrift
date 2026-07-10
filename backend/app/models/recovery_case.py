import enum
import uuid

from sqlalchemy import Enum, ForeignKey, Numeric, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPk


class CaseStatus(str, enum.Enum):
    open = "open"
    in_review = "in_review"
    resolved = "resolved"
    dismissed = "dismissed"


class MatchSource(str, enum.Enum):
    """How the term↔invoice-line link behind this case was made: by the
    automatic keyword matcher, or asserted by a human from the Unmatched
    lines view. Kept distinct so manually-established cases are never
    mistaken for (or later trained on as) automatic matcher output."""

    auto = "auto"
    manual = "manual"


class DismissReason(str, enum.Enum):
    """Categorical reason codes rather than free text — this is the signal
    the leakage scoring model (services/scoring.py) will eventually train
    on once enough dismissed cases accumulate."""

    not_a_leak = "not_a_leak"
    immaterial_amount = "immaterial_amount"
    customer_relationship = "customer_relationship"
    duplicate = "duplicate"
    other = "other"


class RecoveryCase(Base, UUIDPk, TimestampMixin):
    __tablename__ = "recovery_cases"
    __table_args__ = (
        # A given contract term vs. a given invoice can only ever produce one
        # open case — this is what makes reconciliation re-runs idempotent
        # (Section 9: "no duplicate recovery cases").
        UniqueConstraint("contract_term_id", "invoice_id", name="uq_recovery_case_term_invoice"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id"))
    customer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("customers.id"))
    contract_term_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("contract_terms.id"))
    invoice_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("invoices.id"))

    expected_amount: Mapped[float] = mapped_column(Numeric(18, 2))
    billed_amount: Mapped[float] = mapped_column(Numeric(18, 2))
    delta_amount: Mapped[float] = mapped_column(Numeric(18, 2))
    confidence_score: Mapped[float] = mapped_column(default=0.0)
    status: Mapped[CaseStatus] = mapped_column(Enum(CaseStatus, name="case_status"), default=CaseStatus.open)
    match_source: Mapped[MatchSource] = mapped_column(
        Enum(MatchSource, name="match_source"), default=MatchSource.auto, server_default="auto"
    )
    dismiss_reason: Mapped[DismissReason | None] = mapped_column(
        Enum(DismissReason, name="dismiss_reason_code"), nullable=True
    )

    # {"clause_text": str, "source_location": str, "invoice_line_refs": [...]}
    evidence: Mapped[dict] = mapped_column(JSONB)
