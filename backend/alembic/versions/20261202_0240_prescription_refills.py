"""Prescription refills.

Revision ID: 20261202_0240
Revises: 20261202_0239
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261202_0240"
down_revision = "20261202_0239"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("prescriptions", sa.Column("refills_allowed", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("prescriptions", sa.Column("refills_used", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("prescriptions", sa.Column("last_refill_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("prescriptions", "last_refill_at")
    op.drop_column("prescriptions", "refills_used")
    op.drop_column("prescriptions", "refills_allowed")
