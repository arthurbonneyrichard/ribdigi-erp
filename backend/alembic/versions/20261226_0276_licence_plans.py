"""Plan and extra branches on lifetime activation codes.

Revision ID: 20261226_0276
Revises: 20261224_0274
Create Date: 2026-12-26

Additive only: two nullable/defaulted columns. Existing codes have no plan and stay unlimited.
Re-point down_revision at the live head if other migrations merge first.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261226_0276"
down_revision = "20261224_0274"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("licence_activations", sa.Column("plan", sa.String(length=12), nullable=True))
    op.add_column("licence_activations", sa.Column("extra_branches", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("licence_activations", "extra_branches")
    op.drop_column("licence_activations", "plan")
