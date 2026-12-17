"""Composite and trigram indexes for the hottest tenant-scoped queries.

Every ERP query filters by tenant_id first; the old single-column indexes made Postgres pick one
column and filter the rest. These match the real list/report patterns (tenant + date/status).
Created CONCURRENTLY-free (plain CREATE INDEX IF NOT EXISTS) so it also runs inside the
migration transaction; on a very large live table, create them by hand with CONCURRENTLY first
(the IF NOT EXISTS makes this migration a no-op afterwards).

Revision ID: 20261206_0255
Revises: 20261203_0254
Create Date: 2026-12-06
"""

from __future__ import annotations

from alembic import op

revision = "20261206_0255"
down_revision = "20261203_0254"
branch_labels = None
depends_on = None

INDEXES = [
    ("ix_tx_tenant_created", "transactions", "tenant_id, created_at DESC"),
    ("ix_tx_tenant_session", "transactions", "tenant_id, session_id"),
    ("ix_si_tenant_created", "sales_invoices", "tenant_id, created_at DESC"),
    ("ix_si_tenant_status", "sales_invoices", "tenant_id, status"),
    ("ix_si_tenant_customer", "sales_invoices", "tenant_id, customer_id"),
    ("ix_stockmv_tenant_created", "stock_movements", "tenant_id, created_at DESC"),
    ("ix_stockmv_tenant_product", "stock_movements", "tenant_id, product_id, created_at DESC"),
    ("ix_jel_tenant_account", "journal_entry_lines", "tenant_id, account_id"),
    ("ix_je_tenant_date", "journal_entries", "tenant_id, entry_date DESC"),
    ("ix_audit_tenant_created", "audit_logs", "tenant_id, created_at DESC"),
    ("ix_products_tenant_active_name", "products", "tenant_id, is_active, name"),
    ("ix_products_tenant_name", "products", "tenant_id, name"),
    ("ix_notifications_tenant_user_status", "notifications", "tenant_id, status, created_at DESC"),
]

# ILIKE '%text%' cannot use a btree index; pg_trgm GIN can.
TRIGRAM = [
    ("ix_products_name_trgm", "products", "name"),
    ("ix_products_sku_trgm", "products", "sku"),
    ("ix_products_barcode_trgm", "products", "barcode"),
]


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    for name, table, cols in INDEXES:
        try:
            with bind.begin_nested():
                op.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({cols})")
        except Exception:  # noqa: BLE001 - column absent on an older schema: skip, never block deploy
            pass
    try:
        with bind.begin_nested():
            op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        for name, table, col in TRIGRAM:
            with bind.begin_nested():
                op.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {table} USING gin ({col} gin_trgm_ops)")
    except Exception:  # noqa: BLE001 - managed Postgres without the extension: btree indexes still help
        pass


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    for name, _t, _c in INDEXES:
        op.execute(f"DROP INDEX IF EXISTS {name}")
    for name, _t, _c in TRIGRAM:
        op.execute(f"DROP INDEX IF EXISTS {name}")
