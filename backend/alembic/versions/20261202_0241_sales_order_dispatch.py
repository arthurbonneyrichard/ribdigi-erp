"""Dispatch details on sales orders (driver, vehicle, notes).

Revision ID: 20261202_0241
Revises: 20261202_0240
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261202_0241"
down_revision = "20261202_0240"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales_orders", sa.Column("driver_name", sa.String(150), nullable=True))
    op.add_column("sales_orders", sa.Column("vehicle_number", sa.String(30), nullable=True))
    op.add_column("sales_orders", sa.Column("dispatch_notes", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("sales_orders", "dispatch_notes")
    op.drop_column("sales_orders", "vehicle_number")
    op.drop_column("sales_orders", "driver_name")
