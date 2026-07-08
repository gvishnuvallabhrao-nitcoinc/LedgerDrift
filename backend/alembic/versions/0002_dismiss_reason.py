"""add dismiss_reason to recovery_cases

Per Improved_Version.md (Rev 3) Section 5.1: dismissing a recovery case in
the Finance Review Queue must capture a reason code, not just flip a status
— that reason is the signal future leakage scoring will train on.

Revision ID: 0002
Revises: 0001
Create Date: 2026-07-07

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    dismiss_reason_code = postgresql.ENUM(
        "not_a_leak",
        "immaterial_amount",
        "customer_relationship",
        "duplicate",
        "other",
        name="dismiss_reason_code",
        create_type=False,
    )
    dismiss_reason_code.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "recovery_cases",
        sa.Column("dismiss_reason", dismiss_reason_code, nullable=True),
    )


def downgrade() -> None:
    op.drop_column("recovery_cases", "dismiss_reason")
    postgresql.ENUM(name="dismiss_reason_code").drop(op.get_bind(), checkfirst=True)
