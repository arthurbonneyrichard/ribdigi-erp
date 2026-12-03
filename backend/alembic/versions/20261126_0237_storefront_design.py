"""Online store design (template choices and colours) kept on the storefront.

Revision ID: 20261126_0237
Revises: 20261124_0236
Create Date: 2026-11-26
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261126_0237"
down_revision = "20261124_0236"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ecommerce_storefronts", sa.Column("site_design", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("ecommerce_storefronts", "site_design")
