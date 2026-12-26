"""Activation codes for the lifetime (own-machine) edition.

Revision ID: 20261224_0274
Revises: 20261207_0273
Create Date: 2026-12-24

Additive only: one new table. Re-point down_revision at the live head if other migrations merge first.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261224_0274"
down_revision = "20261206_0255"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "licence_activations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("code_hint", sa.String(length=8), nullable=False),
        sa.Column("company", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("admin_email", sa.String(length=200), nullable=False),
        sa.Column("industry", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("machine", sa.String(length=24), nullable=True),
        sa.Column("licence_id", sa.String(length=36), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("activated_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_licence_activations_code_hash"), "licence_activations", ["code_hash"], unique=True)
    op.create_index(op.f("ix_licence_activations_status"), "licence_activations", ["status"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_licence_activations_status"), table_name="licence_activations")
    op.drop_index(op.f("ix_licence_activations_code_hash"), table_name="licence_activations")
    op.drop_table("licence_activations")
