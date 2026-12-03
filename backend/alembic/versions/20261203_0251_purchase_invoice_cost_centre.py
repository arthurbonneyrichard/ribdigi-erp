"""Optional cost centre tag on purchase invoices (reporting only).

Revision ID: 20261203_0251
Revises: 20261203_0250
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261203_0251"
down_revision = "20261203_0250"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("purchase_invoices", sa.Column("cost_centre_id", sa.String(36), sa.ForeignKey("cost_centres.id"), nullable=True))


def downgrade() -> None:
    op.drop_column("purchase_invoices", "cost_centre_id")
