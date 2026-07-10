"""add 'xero' to source_system enum

Revision ID: 0004
Revises: 0003
Create Date: 2026-07-09

"""
from typing import Sequence, Union

from alembic import op

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Adding an enum value is not transactional-safe to combine with using
    # that value in the same migration, but adding it alone is fine.
    op.execute("ALTER TYPE source_system ADD VALUE IF NOT EXISTS 'xero'")


def downgrade() -> None:
    # Postgres has no ALTER TYPE ... DROP VALUE. Downgrading a live enum
    # value removal safely requires rebuilding the type, which is overkill
    # for a value that's additive-only; intentionally a no-op.
    pass
