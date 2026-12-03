"""Market list: a saved draft purchase order, printed as a shopping sheet, then bought and received."""

from __future__ import annotations

import pyotp
import pytest

from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio


async def _admin(ac, seed):
    code = pyotp.TOTP(seed["super_totp_secret"]).now()
    return await auth_headers(ac, email="super@alpha.example.com", tenant_slug="alpha", totp_code=code)


async def test_market_list_prints_and_stays_inside_the_company(client):
    ac, seed = client
    h = await _admin(ac, seed)
    seller = (await ac.post("/api/v1/suppliers", headers=h, json={"name": "Makola Market"})).json()["data"]
    created = await ac.post(
        "/api/v1/purchasing/orders",
        headers=h,
        json={
            "supplier_id": seller["id"],
            "items": [{"product_id": seed["p1"].id, "quantity": 3, "unit_price": 0, "tax_rate": 0}],
            "notes": "Market list: tomatoes first, fresh",
        },
    )
    assert created.status_code == 200, created.text
    po = created.json()["data"]
    assert po["status"] == "draft"

    sheet = await ac.get(f"/api/v1/purchasing/orders/{po['id']}/market-list", headers=h)
    assert sheet.status_code == 200 and "text/html" in sheet.headers["content-type"]
    page = sheet.text
    assert po["po_number"] in page and "Makola Market" in page
    assert seed["p1"].name in page or seed["p1"].sku in page
    assert "Market day" not in page  # no day chosen yet
    assert "Price paid" in page and "Got it" in page and "Shopper" in page
    assert "tomatoes first, fresh" in page and "Market list:" not in page.split("Notes", 1)[-1][:40]
    assert "Est. price" not in page  # no estimates entered, so no estimate column

    dated = await ac.post(
        f"/api/v1/purchasing/orders/{po['id']}/amend",
        headers=h,
        json={"reason": "Market day", "due_date": "2026-12-10"},
    )
    assert dated.status_code == 200, dated.text
    assert "Market day" in (await ac.get(f"/api/v1/purchasing/orders/{po['id']}/market-list", headers=h)).text

    # With estimates the column and total appear.
    priced = await ac.post(
        "/api/v1/purchasing/orders",
        headers=h,
        json={
            "supplier_id": seller["id"],
            "items": [{"product_id": seed["p1"].id, "quantity": 2, "unit_price": 7.5, "tax_rate": 0}],
            "notes": "Market list",
        },
    )
    page2 = (await ac.get(f"/api/v1/purchasing/orders/{priced.json()['data']['id']}/market-list", headers=h)).text
    assert "Est. price" in page2 and "Estimated total" in page2

    # Another company cannot print it, and a bad id is refused.
    other = await auth_headers(ac, email="cashier@beta.example.com", tenant_slug="beta")
    assert (await ac.get(f"/api/v1/purchasing/orders/{po['id']}/market-list", headers=other)).status_code in (403, 404)
    assert (await ac.get("/api/v1/purchasing/orders/not-an-id/market-list", headers=h)).status_code == 422


async def test_market_list_can_be_priced_then_received_like_any_order(client):
    ac, seed = client
    h = await _admin(ac, seed)
    seller = (await ac.post("/api/v1/suppliers", headers=h, json={"name": "Kaneshie Market"})).json()["data"]
    po = (
        await ac.post(
            "/api/v1/purchasing/orders",
            headers=h,
            json={
                "supplier_id": seller["id"],
                "items": [{"product_id": seed["p1"].id, "quantity": 4, "unit_price": 0, "tax_rate": 0}],
                "notes": "Market list",
            },
        )
    ).json()["data"]
    amended = await ac.post(
        f"/api/v1/purchasing/orders/{po['id']}/amend",
        headers=h,
        json={
            "reason": "Prices at the market",
            "items": [{"product_id": seed["p1"].id, "quantity": 4, "unit_price": 6, "tax_rate": 0}],
        },
    )
    assert amended.status_code == 200, amended.text
    assert amended.json()["data"]["total_amount"] == 24
    assert (await ac.post(f"/api/v1/purchasing/orders/{po['id']}/issue", headers=h)).status_code == 200
    again = (await ac.get(f"/api/v1/purchasing/orders/{po['id']}", headers=h)).json()["data"]
    assert again["status"] == "sent" and again["notes"].lower().startswith("market list")


def test_market_list_is_wired_into_the_restaurant_purchasing_screen():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    page = (root / "frontend" / "app" / "(dashboard)" / "restaurant" / "purchasing" / "page.tsx").read_text(encoding="utf-8")
    assert "aria-label=\"Write a market shopping list\"" in page
    assert "/purchasing/orders/${poId}/market-list" in page
    assert "aria-label=\"Save and print market list\"" in page
    assert "aria-label=\"Print market list\"" in page
    assert "I bought these" in page
    assert "/purchasing/orders/${list.id}/amend" in page
    assert "reason: 'Market day'" in page
    docs = (root / "docs" / "API_DOCUMENTATION.md").read_text(encoding="utf-8")
    assert "purchasing/orders/{po_id}/market-list" in docs


def test_market_list_is_wired_into_the_retail_purchasing_screen():
    from pathlib import Path

    base = Path(__file__).resolve().parents[2] / "frontend" / "app" / "(dashboard)" / "purchasing"
    panel = (base / "MarketListPanel.tsx").read_text(encoding="utf-8")
    page = (base / "page.tsx").read_text(encoding="utf-8")
    assert "<MarketListPanel" in page
    assert "/purchasing/orders/${po.id}/market-list" in panel
    assert "aria-label=\"Save and print market list\"" in panel
    assert "I bought these" in panel and "/purchasing/orders/${po.id}/amend" in panel
