"""manual_matches table + match_source on recovery_cases

The automatic matcher is keyword/word-overlap based; an invoice line that
shares no vocabulary with any contract term silently never produces a case.
The Unmatched lines view surfaces those lines and lets a human link one to a
specific contract term. Each link is stored as its own manual_matches row
(a self-contained labeled example for later matcher training — full line
snapshot, not just an index), and any case created from it is marked
match_source=manual so it's never mistaken for automatic matcher output.

Revision ID: 0007
Revises: 0006
Create Date: 2026-07-09

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    match_source = postgresql.ENUM("auto", "manual", name="match_source", create_type=False)
    match_source.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "recovery_cases",
        sa.Column("match_source", match_source, nullable=False, server_default="auto"),
    )

    op.create_table(
        "manual_matches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("invoices.id"), nullable=False),
        sa.Column("line_index", sa.Integer(), nullable=False),
        sa.Column("line_item", postgresql.JSONB(), nullable=False),
        sa.Column(
            "contract_term_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("contract_terms.id"), nullable=False
        ),
        sa.Column("linked_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "recovery_case_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("recovery_cases.id"), nullable=True
        ),
        sa.UniqueConstraint("invoice_id", "line_index", "contract_term_id", name="uq_manual_match_line_term"),
    )


def downgrade() -> None:
    op.drop_table("manual_matches")
    op.drop_column("recovery_cases", "match_source")
    postgresql.ENUM(name="match_source").drop(op.get_bind(), checkfirst=True)
