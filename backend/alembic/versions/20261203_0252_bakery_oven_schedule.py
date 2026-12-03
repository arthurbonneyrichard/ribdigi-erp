"""Oven and start time on bakery production orders.

Revision ID: 20261203_0252
Revises: 20261203_0251
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261203_0252"
down_revision = "20261203_0251"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bakery_production_orders", sa.Column("oven", sa.String(60), nullable=True))
    op.add_column("bakery_production_orders", sa.Column("oven_start_at", sa.DateTime(), nullable=True))
    op.add_column("bakery_production_orders", sa.Column("oven_minutes", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("bakery_production_orders", "oven_minutes")
    op.drop_column("bakery_production_orders", "oven_start_at")
    op.drop_column("bakery_production_orders", "oven")
