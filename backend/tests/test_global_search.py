"""Global search: groups follow the caller's module permissions and never cross companies."""

from __future__ import annotations

import pytest

from tests.conftest import auth_headers
from tests.test_sales_order_fulfillment import _super


@pytest.mark.asyncio
async def test_search_finds_own_company_only(client, db_session, seeded):
    ac, seed = client
    admin = await _super(ac, seed)
    r = await ac.get("/api/v1/search?q=Alpha", headers=admin)
    assert r.status_code == 200, r.text
    groups = {g["key"]: g for g in r.json()["data"]["groups"]}
    assert any("Alpha Widget" == i["title"] for i in groups["products"]["items"])
    assert any("Alpha Customer" == i["title"] for i in groups["customers"]["items"])
    # Another company's rows never appear.
    other = await ac.get("/api/v1/search?q=Beta", headers=admin)
    assert other.json()["data"]["groups"] == []


@pytest.mark.asyncio
async def test_search_rejects_short_or_url_terms_and_needs_login(client, db_session, seeded):
    ac, seed = client
    admin = await _super(ac, seed)
    assert (await ac.get("/api/v1/search?q=a", headers=admin)).status_code == 422
    assert (await ac.get("/api/v1/search?q=http://x.example", headers=admin)).status_code == 422
    assert (await ac.get("/api/v1/search?q=Alpha")).status_code in (401, 403)


@pytest.mark.asyncio
async def test_search_hides_groups_the_role_cannot_read(client, db_session, seeded):
    ac, seed = client
    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    r = await ac.get("/api/v1/search?q=Alpha", headers=cashier)
    assert r.status_code == 200, r.text
    keys = {g["key"] for g in r.json()["data"]["groups"]}
    assert "suppliers" not in keys  # cashiers have no purchasing access
