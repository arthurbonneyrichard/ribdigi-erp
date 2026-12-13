"""Screens ask for their settings more than once on a first visit. When two requests both find
nothing saved yet, the loser must use what the other one made, not fail with "record already exists".
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app import backup as backup_svc
from app import models as m
from app import restaurant_menu as menu_svc


def _miss_first_lookup(monkeypatch, db):
    """Act like the second request: it looked before the first one had saved."""
    real_execute = db.execute
    looked = []

    class NothingYet:
        def scalar_one_or_none(self):
            return None

    async def execute(*args, **kwargs):
        if not looked:
            looked.append(True)
            return NothingYet()
        return await real_execute(*args, **kwargs)

    monkeypatch.setattr(db, "execute", execute)


async def _tenant(db) -> m.Tenant:
    tenant = m.Tenant(slug="first-visit", company_name="First Visit Co", status="active", industry="restaurant")
    db.add(tenant)
    await db.commit()
    return tenant


@pytest.mark.asyncio
async def test_losing_the_race_to_create_backup_settings(db_session, monkeypatch):
    tenant = await _tenant(db_session)
    first = await backup_svc.get_or_create_settings(db_session, tenant.id)
    await db_session.commit()

    _miss_first_lookup(monkeypatch, db_session)
    second = await backup_svc.get_or_create_settings(db_session, tenant.id)
    await db_session.commit()

    assert second.tenant_id == first.tenant_id
    count = select(func.count()).select_from(m.BackupSettings)
    assert (await db_session.execute(count)).scalar_one() == 1


@pytest.mark.asyncio
async def test_losing_the_race_to_create_the_digital_menu(db_session, monkeypatch):
    tenant = await _tenant(db_session)
    first = await menu_svc.ensure_menu(db_session, tenant)
    await db_session.commit()
    token = first.public_token

    _miss_first_lookup(monkeypatch, db_session)
    second = await menu_svc.ensure_menu(db_session, tenant)
    await db_session.commit()

    assert second.public_token == token
    count = select(func.count()).select_from(m.RestaurantMenuSettings)
    assert (await db_session.execute(count)).scalar_one() == 1
