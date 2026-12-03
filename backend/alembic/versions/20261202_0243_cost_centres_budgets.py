"""Cost/profit centres, journal line tags and account budgets.

Revision ID: 20261202_0243
Revises: 20261202_0242
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261202_0243"
down_revision = "20261202_0242"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cost_centres",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False, index=True),
        sa.Column("code", sa.String(30), nullable=False),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False, server_default="cost"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "code"),
    )
    op.add_column(
        "journal_entry_lines",
        sa.Column("cost_centre_id", sa.String(36), sa.ForeignKey("cost_centres.id"), nullable=True),
    )
    op.create_index("ix_journal_entry_lines_cost_centre_id", "journal_entry_lines", ["cost_centre_id"])
    op.create_table(
        "account_budgets",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False, index=True),
        sa.Column("year", sa.Integer(), nullable=False, index=True),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False, index=True),
        sa.Column("cost_centre_id", sa.String(36), sa.ForeignKey("cost_centres.id"), nullable=True, index=True),
        sa.Column("monthly", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("account_budgets")
    op.drop_index("ix_journal_entry_lines_cost_centre_id", table_name="journal_entry_lines")
    op.drop_column("journal_entry_lines", "cost_centre_id")
    op.drop_table("cost_centres")
