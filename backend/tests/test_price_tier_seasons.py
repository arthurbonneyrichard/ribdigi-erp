"""Seasonal price tiers and the per-group price-list view."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from tests.test_sales_order_fulfillment import _super
from tests.test_trade_channels import set_tenant_industry


def _d(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


@pytest.mark.asyncio
async def test_season_controls_which_tier_prices_the_order(client, db_session, seeded):
    ac, seed = client
    await set_tenant_industry(db_session, seed["t1"], "wholesale")
    admin = await _super(ac, seed)
    pid = seed["p1"].id
    base = f"/api/v1/products/{pid}/price-tiers"
    assert (await ac.patch(f"/api/v1/products/{pid}", headers=admin, json={"selling_price": 10})).status_code == 200

    ok = await ac.post(base, headers=admin, json={"min_qty": 5, "unit_price": 8})
    assert ok.status_code == 200 and ok.json()["data"]["valid_from"] is None
    # Past season and future season never apply; the open tier still does.
    assert (await ac.post(base, headers=admin, json={"min_qty": 5, "unit_price": 1, "valid_from": _d(-30), "valid_to": _d(-10)})).status_code == 200
    assert (await ac.post(base, headers=admin, json={"min_qty": 5, "unit_price": 2, "valid_from": _d(10), "valid_to": _d(20)})).status_code == 200
    # Backwards range and junk dates are refused.
    assert (await ac.post(base, headers=admin, json={"min_qty": 5, "unit_price": 3, "valid_from": _d(5), "valid_to": _d(1)})).status_code == 400
    assert (await ac.post(base, headers=admin, json={"min_qty": 5, "unit_price": 3, "valid_from": "not-a-date"})).status_code == 422

    order = {"customer_id": seed["party1"].id, "items": [{"product_id": pid, "quantity": 5}]}
    r = await ac.post("/api/v1/sales/orders", headers=admin, json=order)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["items"][0]["unit_price"] == 8

    # A season covering today beats nothing else only if it is the best (highest min_qty) tier.
    assert (await ac.post(base, headers=admin, json={"min_qty": 5, "unit_price": 6, "valid_from": _d(-1), "valid_to": _d(1)})).status_code == 200
    tiers = (await ac.get(base, headers=admin)).json()["data"]
    assert len(tiers) == 4


@pytest.mark.asyncio
async def test_group_price_list_view_is_scoped_to_the_group(client, db_session, seeded):
    ac, seed = client
    await set_tenant_industry(db_session, seed["t1"], "wholesale")
    admin = await _super(ac, seed)
    pid = seed["p1"].id
    g = await ac.post("/api/v1/customers/groups", headers=admin, json={"name": "Distributors"})
    assert g.status_code == 200, g.text
    gid = g.json()["data"]["id"]
    await ac.post(f"/api/v1/products/{pid}/price-tiers", headers=admin, json={"min_qty": 10, "unit_price": 7, "customer_group_id": gid})
    await ac.post(f"/api/v1/products/{pid}/price-tiers", headers=admin, json={"min_qty": 10, "unit_price": 9})
    view = await ac.get(f"/api/v1/customers/groups/{gid}/price-list", headers=admin)
    assert view.status_code == 200, view.text
    data = view.json()["data"]
    assert data["group_name"] == "Distributors" and data["count"] == 1
    assert data["items"][0]["product_name"] == "Alpha Widget" and data["items"][0]["current"] is True
    assert (await ac.get("/api/v1/customers/groups/not-a-uuid/price-list", headers=admin)).status_code == 422


@pytest.mark.asyncio
async def test_retail_price_uses_a_tier_only_when_it_is_shared_with_retail(client, db_session, seeded):
    ac, seed = client
    admin = await _super(ac, seed)
    pid = seed["p1"].id
    assert (await ac.patch(f"/api/v1/products/{pid}", headers=admin, json={"selling_price": 10})).status_code == 200
    base = f"/api/v1/products/{pid}/price-tiers"

    async def price(qty: int) -> float:
        r = await ac.get(f"/api/v1/products/{pid}/price?quantity={qty}", headers=admin)
        assert r.status_code == 200, r.text
        return r.json()["data"].get("unit_price", r.json()["data"].get("price"))

    # A wholesale tier does not touch retail pricing.
    assert (await ac.post(base, headers=admin, json={"min_qty": 3, "unit_price": 7})).status_code == 200
    assert await price(3) == 10
    # Shared with retail on purpose: now it applies.
    shared = await ac.post(base, headers=admin, json={"min_qty": 3, "unit_price": 7, "applies_to_retail": True})
    assert shared.status_code == 200 and shared.json()["data"]["applies_to_retail"] is True
    assert await price(3) == 7
    assert await price(2) == 10
