import enum
import uuid

from sqlalchemy import Enum, ForeignKey, Numeric, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPk


class TermType(str, enum.Enum):
    price = "price"
    escalator = "escalator"
    discount = "discount"
    entitlement = "entitlement"


class ReviewStatus(str, enum.Enum):
    auto_approved = "auto_approved"
    pending_review = "pending_review"
    approved = "approved"
    rejected = "rejected"


class ContractTerm(Base, UUIDPk, TimestampMixin):
    """The entitlement graph: one row per extracted, evidence-backed contract term."""

    __tablename__ = "contract_terms"

    contract_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("contracts.id"))
    term_type: Mapped[TermType] = mapped_column(Enum(TermType, name="term_type"))

    value: Mapped[float] = mapped_column(Numeric(18, 4))
    unit: Mapped[str] = mapped_column(String(32))  # e.g. "usd", "percent", "usd_per_unit"
    # Nullable: flat prices and many entitlements have no associated date at
    # all — that's normal, not missing data. Escalators (always) and
    # discounts (unless no_expiration) require one; see confidence.py's
    # _is_date_required for the enforcement.
    effective_date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    no_expiration: Mapped[bool] = mapped_column(default=False)

    # --- Section 5 verification fields (non-negotiable) ---
    confidence_score: Mapped[float] = mapped_column(default=0.0)
    source_clause_text: Mapped[str] = mapped_column(String)
    # Product/service/entitlement name, when the contract identifies one —
    # kept separate from source_clause_text (which stays a clean, exact
    # evidence quote per Section 5) so it can widen reconciliation matching
    # without polluting what Finance sees as "the source clause." Found
    # necessary live: a structured/tabular contract had "Enterprise AI
    # License" as a Product Name field in a different row than the price,
    # so no keyword-overlap matcher using source_clause_text alone could
    # ever connect it to an invoice line saying "Enterprise AI License".
    product_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    source_location: Mapped[str] = mapped_column(String(256))  # e.g. "page 3, section 4.2"
    review_status: Mapped[ReviewStatus] = mapped_column(
        Enum(ReviewStatus, name="review_status"), default=ReviewStatus.pending_review
    )

    # Rules-based sanity check results, kept alongside the model-reported score for auditability.
    sanity_checks: Mapped[dict] = mapped_column(JSONB, default=dict)

    contract: Mapped["Contract"] = relationship(back_populates="terms")

    @property
    def is_eligible_for_reconciliation(self) -> bool:
        return self.review_status in (ReviewStatus.auto_approved, ReviewStatus.approved)
