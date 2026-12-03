"""Bakery production orders (plan, bake, yield, labour, quality check).

Revision ID: 20261202_0239
Revises: 20261202_0238
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261202_0239"
down_revision = "20261202_0238"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "bakery_production_orders",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False, index=True),
        sa.Column("order_number", sa.String(40), nullable=False),
        sa.Column("recipe_id", sa.String(36), sa.ForeignKey("bakery_recipes.id"), nullable=False, index=True),
        sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id"), nullable=False, index=True),
        sa.Column("planned_date", sa.Date(), nullable=False, index=True),
        sa.Column("planned_batches", sa.Numeric(14, 3), nullable=False),
        sa.Column("planned_qty", sa.Numeric(14, 3), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="planned", index=True),
        sa.Column("assigned_to", sa.String(36), nullable=True),
        sa.Column("actual_qty", sa.Numeric(14, 3), nullable=True),
        sa.Column("yield_pct", sa.Numeric(7, 2), nullable=True),
        sa.Column("labour_minutes", sa.Numeric(10, 2), nullable=False, server_default="0"),
        sa.Column("labour_cost", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("ingredient_cost", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("qc_status", sa.String(10), nullable=False, server_default="none"),
        sa.Column("qc_notes", sa.Text(), nullable=True),
        sa.Column("batch_id", sa.String(36), sa.ForeignKey("bakery_batches.id"), nullable=True, index=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("tenant_id", "order_number", name="uq_bakery_prod_order_number"),
    )


def downgrade() -> None:
    op.drop_table("bakery_production_orders")
