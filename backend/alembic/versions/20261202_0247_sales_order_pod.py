"""Proof of delivery on sales orders (who received the goods).

Revision ID: 20261202_0247
Revises: 20261202_0246
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261202_0247"
down_revision = "20261202_0246"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales_orders", sa.Column("pod_received_by", sa.String(150), nullable=True))
    op.add_column("sales_orders", sa.Column("pod_notes", sa.Text(), nullable=True))
    op.add_column("sales_orders", sa.Column("pod_recorded_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("sales_orders", "pod_recorded_at")
    op.drop_column("sales_orders", "pod_notes")
    op.drop_column("sales_orders", "pod_received_by")
