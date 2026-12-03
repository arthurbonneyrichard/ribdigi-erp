"""Weighing-scale labels: the item code finds the product and the weight becomes the quantity."""

from __future__ import annotations

import pytest

from app.retail_scale import split_label
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio

SCALE = "/api/v1/pos/scale"


def _ean(first12: str) -> str:
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(first12))
    return first12 + str((10 - total % 10) % 10)


async def test_reading_the_digits():
    config = {"enabled": True, "prefixes": ["20", "21"], "item_digits": 5, "decimals": 3}
    assert split_label(_ean("200012300735"), config) == ("00123", 0.735)
    assert split_label(_ean("210012312500"), config) == ("00123", 12.5)
    assert split_label(_ean("200123400735"), {**config, "item_digits": 6}) == ("012340", 0.735)
    assert split_label(_ean("290012300735"), config) is None  # not one of the shop's prefixes
    assert split_label(_ean("200012300735"), {**config, "enabled": False}) is None
    good = _ean("200012300735")
    assert split_label(good[:-1] + str((int(good[-1]) + 1) % 10), config) is None  # wrong check digit
    assert split_label("2000123", config) is None


async def test_a_weighed_item_is_found_sold_and_taken_from_stock(client, db_session):
    ac, seed = client
    h = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    product = seed["p1"]
    product.stock_qty = 20
    product.selling_price = 30
    product.barcode = "00123"
    await db_session.commit()
    product_id = product.id
    label = _ean("200012300735")

    off = await ac.get(f"{SCALE}/read", headers=h, params={"code": label})
    assert off.json()["data"] == {"matched": False}, off.text
    saved = await ac.put(SCALE, headers=h, json={"enabled": True, "prefixes": ["20"], "item_digits": 5, "decimals": 3})
    assert saved.status_code == 200, saved.text
    read = await ac.get(f"{SCALE}/read", headers=h, params={"code": label})
    assert read.json()["data"] == {"matched": True, "product_id": product_id, "item_code": "00123", "quantity": 0.735}, read.text
    unknown = await ac.get(f"{SCALE}/read", headers=h, params={"code": _ean("200099900735")})
    assert unknown.status_code == 404 and "00999" in unknown.text
    empty = await ac.get(f"{SCALE}/read", headers=h, params={"code": _ean("200012300000")})
    assert empty.status_code == 422, empty.text

    current = (await ac.get("/api/v1/pos/sessions/current", headers=h)).json()["data"]
    if not current:
        await ac.post("/api/v1/pos/sessions/open", headers=h, json={"opening_cash": 0})
    sale = await ac.post("/api/v1/pos/sales", headers=h, json={"items": [{"product_id": product_id, "quantity": 0.735}]})
    assert sale.status_code == 200, sale.text
    assert sale.json()["data"]["subtotal"] == 22.05
    receipt = await ac.get(f"/api/v1/pos/sales/{sale.json()['data']['id']}/receipt", headers=h, params={"format": "text"})
    assert receipt.status_code == 200 and "0.735" in receipt.text, receipt.text[:900]
    db_session.expire_all()
    await db_session.refresh(seed["p1"])
    assert round(float(seed["p1"].stock_qty), 3) == 19.265

    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get(f"{SCALE}/read", headers=cashier, params={"code": label})).status_code == 200
    refused = await ac.put(SCALE, headers=cashier, json={"enabled": False, "prefixes": ["20"], "item_digits": 5, "decimals": 3})
    assert refused.status_code == 403
    bad = await ac.put(SCALE, headers=h, json={"enabled": True, "prefixes": ["40"], "item_digits": 5, "decimals": 3})
    assert bad.status_code == 422
