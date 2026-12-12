"""A restaurant website order can be paid online: the payment row points at its order.

Revision ID: 20261212_0290
Revises: 20261206_0255
Create Date: 2026-12-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261212_0290"
down_revision = "20261206_0255"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("till_payment_intents", sa.Column("order_id", sa.String(36), nullable=True))
    op.create_index("ix_till_payment_intents_order_id", "till_payment_intents", ["order_id"])


def downgrade() -> None:
    op.drop_index("ix_till_payment_intents_order_id", table_name="till_payment_intents")
    op.drop_column("till_payment_intents", "order_id")
