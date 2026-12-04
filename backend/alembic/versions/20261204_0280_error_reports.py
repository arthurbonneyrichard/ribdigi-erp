"""Company error log

Revision ID: 20261204_0280
Revises: 20261203_0252
Create Date: 2026-12-04

Numbers 0253-0254, 0260-0263 and 0270 are used by branches waiting to be merged. Whichever side
reaches a database first keeps its place; the other re-points its first revision after it, or
that database would silently skip migrations.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261204_0280"
down_revision = "20261203_0252"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "error_reports",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("user_id", sa.String(36), nullable=True),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("reference", sa.String(64), nullable=True),
        sa.Column("source", sa.String(10), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("severity", sa.String(10), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("message", sa.String(600), nullable=False),
        sa.Column("module", sa.String(40), nullable=False),
        sa.Column("method", sa.String(8), nullable=False),
        sa.Column("path", sa.String(300), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("error_code", sa.String(80), nullable=True),
        sa.Column("diagnostic", sa.String(200), nullable=True),
        sa.Column("device_id", sa.String(64), nullable=True),
        sa.Column("occurrences", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.Column("resolved_by", sa.String(36), nullable=True),
        sa.Column("resolution_note", sa.String(500), nullable=True),
    )
    op.create_index("ix_error_reports_tenant_seen", "error_reports", ["tenant_id", "last_seen_at"])
    op.create_index("ix_error_reports_tenant_fingerprint", "error_reports", ["tenant_id", "fingerprint"])
    op.create_index("ix_error_reports_tenant_reference", "error_reports", ["tenant_id", "reference"])


def downgrade() -> None:
    op.drop_table("error_reports")
