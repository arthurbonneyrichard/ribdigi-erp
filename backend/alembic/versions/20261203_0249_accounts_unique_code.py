"""One account code per company: unique (tenant_id, code) on accounts.

The index is created only when no company already holds duplicate codes. If it
finds some it leaves the data alone, prints the offending rows and skips, because
merging accounts would have to re-point journal lines and needs a person to decide.
After fixing the duplicates, create it by hand (re-running upgrade does nothing, the revision
is already recorded): CREATE UNIQUE INDEX uq_accounts_tenant_code ON accounts (tenant_id, code)

Revision ID: 20261203_0249
Revises: 20261202_0248
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261203_0249"
down_revision = "20261202_0248"
branch_labels = None
depends_on = None

INDEX = "uq_accounts_tenant_code"


def upgrade() -> None:
    bind = op.get_bind()
    dupes = bind.execute(
        sa.text(
            "SELECT tenant_id, code, COUNT(*) AS n FROM accounts "
            "GROUP BY tenant_id, code HAVING COUNT(*) > 1"
        )
    ).fetchall()
    if dupes:
        print(f"[0249] SKIPPED {INDEX}: {len(dupes)} duplicate (tenant_id, code) pairs, e.g. {[tuple(r) for r in dupes[:5]]}")
        return
    op.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS {INDEX} ON accounts (tenant_id, code)")


def downgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {INDEX}")
