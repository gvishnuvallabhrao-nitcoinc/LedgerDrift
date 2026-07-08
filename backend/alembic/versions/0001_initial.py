"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-07-07

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("name", sa.String(), nullable=False, unique=True),
    )

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("email", sa.String(), nullable=False, unique=True),
        sa.Column("hashed_password", sa.String(), nullable=False),
        sa.Column("full_name", sa.String(), server_default=""),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true()),
    )
    op.create_index("ix_users_email", "users", ["email"])

    op.create_table(
        "customers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("currency", sa.String(), server_default="USD"),
    )

    contract_status = postgresql.ENUM(
        "uploaded", "extracting", "extracted", "failed", name="contract_status", create_type=False
    )
    contract_status.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "contracts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("source_file", sa.String(), nullable=False),
        sa.Column("status", contract_status, nullable=False, server_default="uploaded"),
    )

    term_type = postgresql.ENUM(
        "price", "escalator", "discount", "entitlement", name="term_type", create_type=False
    )
    term_type.create(op.get_bind(), checkfirst=True)
    review_status = postgresql.ENUM(
        "auto_approved", "pending_review", "approved", "rejected", name="review_status", create_type=False
    )
    review_status.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "contract_terms",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("contract_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("contracts.id"), nullable=False),
        sa.Column("term_type", term_type, nullable=False),
        sa.Column("value", sa.Numeric(18, 4), nullable=False),
        sa.Column("unit", sa.String(32), nullable=False),
        sa.Column("effective_date", sa.String(32), nullable=False),
        sa.Column("confidence_score", sa.Float(), server_default="0"),
        sa.Column("source_clause_text", sa.String(), nullable=False),
        sa.Column("source_location", sa.String(256), nullable=False),
        sa.Column("review_status", review_status, nullable=False, server_default="pending_review"),
        sa.Column("sanity_checks", postgresql.JSONB(), server_default="{}"),
    )

    source_system = postgresql.ENUM(
        "csv", "quickbooks", "salesforce", "hubspot", "netsuite", "sap", name="source_system", create_type=False
    )
    source_system.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "invoices",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("source_system", source_system, nullable=False),
        sa.Column("invoice_date", sa.String(32), nullable=False),
        sa.Column("line_items", postgresql.JSONB(), nullable=False),
        sa.Column("raw_payload", postgresql.JSONB(), server_default="{}"),
    )

    run_status = postgresql.ENUM("running", "completed", "failed", name="run_status", create_type=False)
    run_status.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "reconciliation_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("status", run_status, nullable=False, server_default="running"),
        sa.Column("cases_created", sa.Integer(), server_default="0"),
        sa.Column("error", sa.String(), server_default=""),
    )

    case_status = postgresql.ENUM(
        "open", "in_review", "resolved", "dismissed", name="case_status", create_type=False
    )
    case_status.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "recovery_cases",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column(
            "contract_term_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("contract_terms.id"), nullable=False
        ),
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("invoices.id"), nullable=False),
        sa.Column("expected_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("billed_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("delta_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("confidence_score", sa.Float(), server_default="0"),
        sa.Column("status", case_status, nullable=False, server_default="open"),
        sa.Column("evidence", postgresql.JSONB(), nullable=False),
        sa.UniqueConstraint("contract_term_id", "invoice_id", name="uq_recovery_case_term_invoice"),
    )


def downgrade() -> None:
    op.drop_table("recovery_cases")
    op.drop_table("reconciliation_runs")
    op.drop_table("invoices")
    op.drop_table("contract_terms")
    op.drop_table("contracts")
    op.drop_table("customers")
    op.drop_table("users")
    op.drop_table("organizations")

    for enum_name in (
        "case_status",
        "run_status",
        "source_system",
        "review_status",
        "term_type",
        "contract_status",
    ):
        postgresql.ENUM(name=enum_name).drop(op.get_bind(), checkfirst=True)
