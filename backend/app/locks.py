"""Row locks for anything that reads a row, decides, then writes.

Call ``lock_row`` first in the function, before reading the row's status or amounts. On Postgres a
second request waits here until the first commits, and ``populate_existing`` then replaces anything
this session had already loaded, so the checks that follow see the committed values.

``FOR NO KEY UPDATE`` (``key_share=True``) serialises writers without blocking the inserts that
merely reference the row.

Lock order, to avoid deadlocks: till sale -> customer/supplier -> document -> numbering -> product.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def lock_row(db: AsyncSession, model, row_id: str | None, tenant_id: str):
    """Lock one of the company's rows and refresh it. None when it is not there."""
    if not row_id:
        return None
    return (
        await db.execute(
            select(model)
            .where(model.id == row_id, model.tenant_id == tenant_id)
            .with_for_update(key_share=True, of=model)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def lock_with_party(db: AsyncSession, model, row_id: str | None, tenant_id: str, party_column: str):
    """Lock the document's customer or supplier, then the document (balances live on the party)."""
    from app import models as m

    party_id = (
        await db.execute(
            select(getattr(model, party_column)).where(model.id == row_id, model.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    await lock_row(db, m.Party, party_id, tenant_id)
    return await lock_row(db, model, row_id, tenant_id)
