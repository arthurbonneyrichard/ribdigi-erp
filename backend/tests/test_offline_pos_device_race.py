"""A till asks for offline access more than once when it first opens. Two of those requests can
both find the device unregistered; the loser must not fail with "That record already exists".
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import models as m
from app import offline_pos as offline_pos_svc


@pytest.mark.asyncio
async def test_losing_the_race_to_register_a_till_device_is_not_an_error(db_session, monkeypatch):
    tenant = m.Tenant(slug="race", company_name="Race Co", status="active", industry="retail")
    db_session.add(tenant)
    await db_session.commit()
    tenant_id = tenant.id

    async def register(label: str):
        return await offline_pos_svc._upsert_device(
            db_session,
            tenant_id=tenant_id,
            device_id="dev-first-open",
            user_id=None,
            store_id=None,
            label=label,
            app_version="web",
            pending_queue_count=0,
        )

    await register("first request")
    await db_session.commit()

    # Act like the second request: it looked before the first one had saved the device.
    real_execute = db_session.execute
    looked = []

    class NotThereYet:
        def scalar_one_or_none(self):
            return None

    async def execute(*args, **kwargs):
        if not looked:
            looked.append(True)
            return NotThereYet()
        return await real_execute(*args, **kwargs)

    monkeypatch.setattr(db_session, "execute", execute)
    await register("second request")
    await db_session.commit()

    devices = (await db_session.execute(select(m.PosDevice).where(m.PosDevice.tenant_id == tenant_id))).scalars().all()
    assert [d.label for d in devices] == ["second request"]
