"""Credit-customer portal: staff-approved link from a storefront shopper to a customer.

Revision ID: 20261203_0253
Revises: 20261203_0252
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261203_0253"
down_revision = "20261203_0263"
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("ecommerce_shoppers")}
    if "portal_party_id" not in cols:
        op.add_column("ecommerce_shoppers", sa.Column("portal_party_id", sa.String(36), sa.ForeignKey("parties.id"), nullable=True))


def downgrade() -> None:
    op.drop_column("ecommerce_shoppers", "portal_party_id")
