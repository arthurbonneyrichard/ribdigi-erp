"""Optional cost centre tag on expenses (reporting only).

Revision ID: 20261202_0246
Revises: 20261202_0245
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261202_0246"
down_revision = "20261202_0245"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("expenses", sa.Column("cost_centre_id", sa.String(36), sa.ForeignKey("cost_centres.id"), nullable=True))
    op.create_index("ix_expenses_cost_centre_id", "expenses", ["cost_centre_id"])


def downgrade() -> None:
    op.drop_index("ix_expenses_cost_centre_id", table_name="expenses")
    op.drop_column("expenses", "cost_centre_id")
