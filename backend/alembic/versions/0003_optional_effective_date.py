"""make contract_terms.effective_date nullable, add no_expiration

Fixes a real bug: effective_date was required for every term_type, but flat
price/entitlement terms often have no associated date at all in the source
contract. Escalators still require one (inherently time-bound); discounts
require one unless no_expiration=true.

Revision ID: 0003
Revises: 0002
Create Date: 2026-07-08

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("contract_terms", "effective_date", existing_type=sa.String(32), nullable=True)
    op.add_column(
        "contract_terms",
        sa.Column("no_expiration", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("contract_terms", "no_expiration")
    # Existing NULL rows would violate NOT NULL on downgrade; backfill first.
    op.execute("UPDATE contract_terms SET effective_date = '' WHERE effective_date IS NULL")
    op.alter_column("contract_terms", "effective_date", existing_type=sa.String(32), nullable=False)
