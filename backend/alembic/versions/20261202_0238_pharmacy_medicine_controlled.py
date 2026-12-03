"""Pharmacy medicine master data and controlled-medicine register.

Revision ID: 20261202_0238
Revises: 20261126_0237
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261202_0238"
down_revision = "20261126_0237"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pharmacy_medicine_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False, index=True),
        sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id"), nullable=False, index=True),
        sa.Column("generic_name", sa.String(150), nullable=True),
        sa.Column("brand_name", sa.String(150), nullable=True),
        sa.Column("active_ingredient", sa.String(150), nullable=True, index=True),
        sa.Column("dosage_form", sa.String(60), nullable=True),
        sa.Column("strength", sa.String(60), nullable=True),
        sa.Column("manufacturer", sa.String(150), nullable=True),
        sa.Column("storage_requirements", sa.String(200), nullable=True),
        sa.Column("control_class", sa.String(20), nullable=False, server_default="none"),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "product_id"),
    )
    op.create_table(
        "pharmacy_controlled_entries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False, index=True),
        sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id"), nullable=False, index=True),
        sa.Column("prescription_id", sa.String(36), sa.ForeignKey("prescriptions.id"), nullable=False, index=True),
        sa.Column("rx_number", sa.String(50), nullable=False),
        sa.Column("prescriber_name", sa.String(150), nullable=True),
        sa.Column("quantity", sa.Numeric(14, 3), nullable=False),
        sa.Column("dispensed_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, index=True),
    )


def downgrade() -> None:
    op.drop_table("pharmacy_controlled_entries")
    op.drop_table("pharmacy_medicine_profiles")
