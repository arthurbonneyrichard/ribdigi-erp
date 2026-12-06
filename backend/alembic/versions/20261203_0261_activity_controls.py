"""Activity review alerts, review decisions and approval limits.

Revision ID: 20261203_0261
Revises: 20261203_0260
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261203_0261"
down_revision = "20261203_0260"
branch_labels = None
depends_on = None


def _id():
    return sa.Column("id", sa.String(36), primary_key=True)


def _tenant():
    return sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "control_settings",
        _id(), _tenant(),
        sa.Column("values", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", name="uq_control_settings_tenant"),
    )
    op.create_index("ix_control_settings_tenant_id", "control_settings", ["tenant_id"])
    op.create_table(
        "control_alerts",
        _id(), _tenant(),
        sa.Column("rule", sa.String(40), nullable=False),
        sa.Column("dedupe_key", sa.String(160), nullable=False),
        sa.Column("severity", sa.String(10), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("outcome", sa.String(24), nullable=True),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("entity_type", sa.String(50), nullable=True),
        sa.Column("entity_id", sa.String(36), nullable=True),
        sa.Column("subject_user_id", sa.String(36), nullable=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "dedupe_key", name="uq_control_alert_key"),
    )
    for column in ("tenant_id", "rule", "status", "subject_user_id", "occurred_at"):
        op.create_index(f"ix_control_alerts_{column}", "control_alerts", [column])
    op.create_table(
        "control_alert_decisions",
        _id(), _tenant(),
        sa.Column("alert_id", sa.String(36), sa.ForeignKey("control_alerts.id"), nullable=False),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("self_review", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    for column in ("tenant_id", "alert_id"):
        op.create_index(f"ix_control_alert_decisions_{column}", "control_alert_decisions", [column])


def downgrade() -> None:
    op.drop_table("control_alert_decisions")
    op.drop_table("control_alerts")
    op.drop_table("control_settings")
