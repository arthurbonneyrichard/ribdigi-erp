"""Credit-customer portal: online payment of an invoice by a linked shopper.

Revision ID: 20261203_0254
Revises: 20261203_0253
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261203_0254"
down_revision = "20261203_0253"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "portal_invoice_payments" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "portal_invoice_payments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False, index=True),
        sa.Column("shopper_id", sa.String(36), sa.ForeignKey("ecommerce_shoppers.id"), nullable=False, index=True),
        sa.Column("invoice_id", sa.String(36), sa.ForeignKey("sales_invoices.id"), nullable=False, index=True),
        sa.Column("reference", sa.String(80), nullable=False, unique=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(10), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("paid_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_portal_invoice_payments_reference", "portal_invoice_payments", ["reference"])


def downgrade() -> None:
    op.drop_table("portal_invoice_payments")
