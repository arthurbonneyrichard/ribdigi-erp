"""CRM leads and customer/lead interactions.

Revision ID: 20261202_0244
Revises: 20261202_0243
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261202_0244"
down_revision = "20261202_0243"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "crm_leads",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False, index=True),
        sa.Column("name", sa.String(180), nullable=False),
        sa.Column("company_name", sa.String(180), nullable=True),
        sa.Column("phone", sa.String(40), nullable=True, index=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("source", sa.String(20), nullable=False, server_default="other"),
        sa.Column("status", sa.String(20), nullable=False, server_default="new", index=True),
        sa.Column("expected_value", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("owner_id", sa.String(36), nullable=True, index=True),
        sa.Column("next_follow_up", sa.Date(), nullable=True, index=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("lost_reason", sa.Text(), nullable=True),
        sa.Column("customer_id", sa.String(36), sa.ForeignKey("parties.id"), nullable=True, index=True),
        sa.Column("created_by", sa.String(36), nullable=True, index=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "crm_interactions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False, index=True),
        sa.Column("lead_id", sa.String(36), sa.ForeignKey("crm_leads.id"), nullable=True, index=True),
        sa.Column("customer_id", sa.String(36), sa.ForeignKey("parties.id"), nullable=True, index=True),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=False, index=True),
        sa.Column("created_by", sa.String(36), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("crm_interactions")
    op.drop_table("crm_leads")
