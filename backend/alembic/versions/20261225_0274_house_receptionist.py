"""Ribdigi House CRM: AI receptionist on WhatsApp.

Revision ID: 20261225_0274
Revises: 20261206_0255
Create Date: 2026-12-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261225_0274"
down_revision = "20261206_0255"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("hc_conversations", sa.Column("ai_paused", sa.Boolean(), server_default="false", nullable=False))
    op.add_column("hc_conversations", sa.Column("ai_note", sa.String(length=200), nullable=True))
    # Chats somebody already has stay with them.
    op.execute("UPDATE hc_conversations SET ai_paused = true WHERE assignee_id IS NOT NULL")
    op.add_column("hc_messages", sa.Column("by_ai", sa.Boolean(), server_default="false", nullable=False))
    op.create_table(
        "hc_receptionist",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("enabled_at", sa.DateTime(), nullable=True),
        sa.Column("enabled_by", sa.String(length=36), nullable=True),
        sa.Column("knowledge", sa.Text(), nullable=False),
        sa.Column("max_per_chat", sa.Integer(), nullable=False),
        sa.Column("max_per_day", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id"),
    )
    op.create_table(
        "hc_ai_turns",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("message_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("model", sa.String(length=60), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["conversation_id"], ["hc_conversations.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("message_id", name="uq_hc_ai_turns_message"),
    )
    op.create_index("ix_hc_ai_turns_period", "hc_ai_turns", ["tenant_id", "created_at"])
    op.create_index(op.f("ix_hc_ai_turns_conversation_id"), "hc_ai_turns", ["conversation_id"])
    op.create_index(op.f("ix_hc_ai_turns_status"), "hc_ai_turns", ["status"])


def downgrade() -> None:
    op.drop_table("hc_ai_turns")
    op.drop_table("hc_receptionist")
    op.drop_column("hc_messages", "by_ai")
    op.drop_column("hc_conversations", "ai_note")
    op.drop_column("hc_conversations", "ai_paused")
