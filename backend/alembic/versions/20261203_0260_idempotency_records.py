"""Retry keys so payments and stock actions are never booked twice.

Revision ID: 20261203_0260
Revises: 20261204_0280
Create Date: 2026-12-03

0253 is the customer portal link, built separately. Whichever of the two merges second must be
re-pointed so the chain keeps one head.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261203_0260"
# Follows the error log (0280), which is ahead of it in the stack; ids are not in date order.
down_revision = "20261204_0280"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "idempotency_records",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("user_id", sa.String(36), nullable=True),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("route", sa.String(80), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("response", sa.JSON(), nullable=True),
        sa.Column("error_status", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("tenant_id", "key", name="uq_idempotency_tenant_key"),
    )
    op.create_index("ix_idempotency_records_tenant_id", "idempotency_records", ["tenant_id"])
    op.create_index("ix_idempotency_records_created_at", "idempotency_records", ["created_at"])


def downgrade() -> None:
    op.drop_table("idempotency_records")
