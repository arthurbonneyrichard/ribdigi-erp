"""Seasonal dates and a retail opt-in on price tiers.

Revision ID: 20261202_0245
Revises: 20261202_0244
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261202_0245"
down_revision = "20261202_0244"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("product_price_tiers", sa.Column("valid_from", sa.DateTime(), nullable=True))
    op.add_column("product_price_tiers", sa.Column("valid_to", sa.DateTime(), nullable=True))
    op.add_column(
        "product_price_tiers",
        sa.Column("applies_to_retail", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("product_price_tiers", "applies_to_retail")
    op.drop_column("product_price_tiers", "valid_to")
    op.drop_column("product_price_tiers", "valid_from")
