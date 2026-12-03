"""Warehouse bins and per-user dashboard widget preferences.

Revision ID: 20261202_0248
Revises: 20261202_0247
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261202_0248"
down_revision = "20261202_0247"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "warehouse_bins",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False, index=True),
        sa.Column("warehouse_id", sa.String(36), sa.ForeignKey("warehouses.id"), nullable=False, index=True),
        sa.Column("code", sa.String(30), nullable=False),
        sa.Column("name", sa.String(120), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "warehouse_id", "code"),
    )
    op.create_table(
        "warehouse_bin_stocks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False, index=True),
        sa.Column("bin_id", sa.String(36), sa.ForeignKey("warehouse_bins.id"), nullable=False, index=True),
        sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id"), nullable=False, index=True),
        sa.Column("quantity", sa.Numeric(14, 3), nullable=False, server_default="0"),
        sa.UniqueConstraint("tenant_id", "bin_id", "product_id"),
    )
    op.create_table(
        "user_dashboard_prefs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False, index=True),
        sa.Column("user_id", sa.String(36), nullable=False, index=True),
        sa.Column("widgets", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "user_id"),
    )


    op.add_column("sales_invoices", sa.Column("cost_centre_id", sa.String(36), sa.ForeignKey("cost_centres.id"), nullable=True))


def downgrade() -> None:
    op.drop_column("sales_invoices", "cost_centre_id")
    op.drop_table("user_dashboard_prefs")
    op.drop_table("warehouse_bin_stocks")
    op.drop_table("warehouse_bins")
