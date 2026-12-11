"""History of customer and supplier imports, so one can be undone.

Revision ID: 20261203_0262
Revises: 20261203_0261
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261203_0262"
down_revision = "20261203_0261"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "party_import_batches" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "party_import_batches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("filename", sa.String(200), nullable=False),
        sa.Column("file_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("record_ids", sa.JSON(), nullable=False),
        sa.Column("created_count", sa.Integer(), nullable=False),
        sa.Column("skipped_count", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("undone_by", sa.String(36), nullable=True),
        sa.Column("undone_at", sa.DateTime(), nullable=True),
        sa.Column("undo_reason", sa.Text(), nullable=True),
    )
    op.create_index("ix_party_import_batches_tenant_id", "party_import_batches", ["tenant_id"])


def downgrade() -> None:
    op.drop_table("party_import_batches")
