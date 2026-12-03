"""A new company's first two product requests must not fail each other while adding default units."""

from __future__ import annotations

import pytest

from app import catalog_meta, schema_compat

pytestmark = pytest.mark.asyncio


async def test_losing_the_race_for_the_default_units_is_not_an_error(client, db_session, monkeypatch):
    _ac, seed = client
    tenant_id = seed["t1"].id
    catalog_meta._ENSURED_AT.pop(tenant_id, None)
    await catalog_meta.ensure_default_catalog(db_session, tenant_id)
    await db_session.commit()

    # The second request looked before the first one saved: it sees nothing and inserts again.
    async def saw_nothing(*_args, **_kwargs):
        return set()

    monkeypatch.setattr(schema_compat, "existing_codes", saw_nothing)
    catalog_meta._ENSURED_AT.pop(tenant_id, None)
    await catalog_meta.ensure_default_catalog(db_session, tenant_id)
    units = await catalog_meta.list_units(db_session, tenant_id)
    codes = [u.code for u in units]
    assert codes and len(codes) == len(set(codes))
