"""Optional cost centre tag on payroll runs (reporting only).

Revision ID: 20261203_0250
Revises: 20261203_0249
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261203_0250"
down_revision = "20261203_0249"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("hrm_payroll_runs", sa.Column("cost_centre_id", sa.String(36), sa.ForeignKey("cost_centres.id"), nullable=True))


def downgrade() -> None:
    op.drop_column("hrm_payroll_runs", "cost_centre_id")
