import uuid

from sqlalchemy import ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPk


class AuditLog(Base, UUIDPk, TimestampMixin):
    """Append-only record of every human decision made through the two
    review gates (and manual matches): who did it, when, and the values in
    play at the time. Cases are accusations about money — "a human approved
    this term at 74% confidence" and "a human overrode the AI's $2,400 with
    $2,000" must be reconstructable later, especially since open cases are
    deliberately updated in place by re-runs (reconciliation.py), which
    would otherwise erase what a reviewer actually saw.

    APPEND-ONLY BY CONTRACT: rows in this table are never updated or
    deleted by application code. There is deliberately no update/delete
    route, and nothing should ever mutate an existing row — an audit trail
    that can be edited isn't one. (timestamp = created_at.)
    """

    __tablename__ = "audit_log"

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id"))
    actor_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    # e.g. term_approved | term_rejected | case_confirmed | case_adjusted |
    #      case_dismissed | manual_match_created
    action: Mapped[str] = mapped_column(String(64))
    # e.g. contract_term | recovery_case | manual_match. No FK on entity_id:
    # it's polymorphic across those tables (and an audit row must survive
    # even if its entity is ever hard-deleted, e.g. by reset_demo_data.py).
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
