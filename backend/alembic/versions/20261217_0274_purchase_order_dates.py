"""When a purchase order was sent, and when delivery is expected.

Revision ID: 20261217_0274
Revises: 20261206_0255
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261217_0274"
down_revision = "20261206_0255"
branch_labels = None
depends_on = None


def upgrade() -> None:
    have = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("purchase_orders")}
    if "sent_at" not in have:
        op.add_column("purchase_orders", sa.Column("sent_at", sa.DateTime(), nullable=True))
    if "expected_date" not in have:
        op.add_column("purchase_orders", sa.Column("expected_date", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("purchase_orders", "expected_date")
    op.drop_column("purchase_orders", "sent_at")
