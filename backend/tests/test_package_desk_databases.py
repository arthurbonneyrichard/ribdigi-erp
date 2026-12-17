"""With one database per desk, the package catalogue is read from the main one."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import db as db_mod
from app import entitlements
from app import models as m
from app.packages_api import _protect_holders
from tests.test_desk_databases import two_desks  # noqa: F401

pytestmark = pytest.mark.asyncio


async def test_a_desk_job_obeys_the_catalogue_in_the_main_database(two_desks):  # noqa: F811
    with db_mod.on_desk("restaurant"):
        async with db_mod.SessionLocal() as s:
            tenant = m.Tenant(
                slug="chop", company_name="Chop", status="active", industry="restaurant", package_code="professional"
            )
            s.add(tenant)
            await s.commit()
            tenant_id = tenant.id
    entitlements.reset_cache()
    with db_mod.on_desk("restaurant"):
        async with db_mod.SessionLocal() as s:
            assert await entitlements.allowed_for(s, tenant_id, "delivery")
            assert await _protect_holders(s, code="professional", industry="*", key="delivery", existing="keep") == 1
            await s.commit()
    with db_mod.on_desk(None):
        async with db_mod.SessionLocal() as s:
            s.add(m.PackageFeature(package_code="professional", industry="*", feature_key="delivery", enabled=False))
            await s.commit()
    entitlements.reset_cache()
    with db_mod.on_desk("restaurant"):
        async with db_mod.SessionLocal() as s:
            await entitlements.load(s, force=True)
            assert not entitlements.package_has("professional", "restaurant", "delivery")
            kept = (await s.execute(select(m.Tenant).where(m.Tenant.id == tenant_id))).scalar_one()
            assert entitlements.tenant_has(kept, "delivery")
