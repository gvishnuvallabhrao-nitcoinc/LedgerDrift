"""add currency to invoices

Roadmap item 4 (currency-mismatch guard): nothing stored what currency an
invoice was denominated in, so a USD contract term matched against an INR
invoice line computed a confident, wrong delta. Backfill deliberately does
NOT default to USD — a real INR customer (Google) already exists whose
invoices and terms are both genuinely INR, and a USD backfill would have
instantly flagged their correct case as a mismatch. Instead: the invoice's
own raw CurrencyCode when present (Xero payloads carry it), else the
customer's configured currency (what a CSV upload implicitly is).

Revision ID: 0009
Revises: 0008
Create Date: 2026-07-10

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("currency", sa.String(8), nullable=True))
    op.execute(
        """
        UPDATE invoices
        SET currency = COALESCE(invoices.raw_payload->>'CurrencyCode', customers.currency)
        FROM customers
        WHERE invoices.customer_id = customers.id
        """
    )


def downgrade() -> None:
    op.drop_column("invoices", "currency")
