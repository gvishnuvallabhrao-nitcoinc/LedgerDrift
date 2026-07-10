"""add product_name to contract_terms

Found via live testing: a structured/tabular contract had its product name
("Enterprise AI License") in a different row/field than the price clause,
so no keyword-overlap matcher using source_clause_text alone could connect
it to an invoice line item using that same product name. product_name is a
dedicated field, kept separate from source_clause_text so the clean
evidence quote shown to Finance (Section 5) isn't affected — it's used
purely to widen reconciliation matching vocabulary.

Revision ID: 0005
Revises: 0004
Create Date: 2026-07-09

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("contract_terms", sa.Column("product_name", sa.String(256), nullable=True))


def downgrade() -> None:
    op.drop_column("contract_terms", "product_name")
