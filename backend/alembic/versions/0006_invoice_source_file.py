"""add source_file to invoices

CSV-uploaded invoices previously had their raw file parsed in memory and
discarded — nothing was ever persisted to show a reviewer the original data
a leak case was built from (contracts already saved their upload via
storage.save_upload(), invoices never did). Nullable because Xero-synced
invoices have no uploaded file at all; their "original" is the raw API
payload already in raw_payload instead.

Revision ID: 0006
Revises: 0005
Create Date: 2026-07-09

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("source_file", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("invoices", "source_file")
