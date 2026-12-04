"""Market list: a saved draft purchase order, printed as a shopping sheet, then bought and received."""

from __future__ import annotations

import pyotp
import pytest

from app import models as m
from app.security import hash_password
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
    assert "GHS 7.50" in page2 and "GHS 15.00" in page2  # money always has two decimals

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


# The two screens' "I bought these" requests, key for key. Every body forbids unknown keys,
# so a screen that sends something wrong only fails when somebody presses the button.
@pytest.mark.parametrize("method", ["cash", "mobile_money"])
@pytest.mark.parametrize("screen", ["retail", "retail-batch", "restaurant"])
async def test_i_bought_these_puts_goods_in_stock_and_pays_the_seller(client, db_session, screen, method):
    ac, seed = client
    h = await _admin(ac, seed)
    product_id = seed["p1"].id
    if screen == "retail-batch":
        row = await db_session.get(m.Product, product_id)
        row.tracks_batches = True
        await db_session.commit()

    async def stock() -> float:
        return float((await ac.get(f"/api/v1/products/{product_id}", headers=h)).json()["data"]["stock_qty"])

    before = await stock()
    seller = (await ac.post("/api/v1/suppliers", headers=h, json={"name": f"Market {screen}"})).json()["data"]
    po = (
        await ac.post(
            "/api/v1/purchasing/orders",
            headers=h,
            json={
                "supplier_id": seller["id"],
                "notes": "Market list",
                "items": [{"product_id": product_id, "quantity": 5, "unit_price": 0, "tax_rate": 0}],
            },
        )
    ).json()["data"]

    amended = await ac.post(
        f"/api/v1/purchasing/orders/{po['id']}/amend",
        headers=h,
        json={
            "reason": "Prices paid at the market",
            "items": [{"product_id": product_id, "quantity": 4, "unit_price": 6.5, "tax_rate": 0}],
        },
    )
    assert amended.status_code == 200, amended.text
    bought = amended.json()["data"]
    assert bought["total_amount"] == 26
    issued = await ac.post(f"/api/v1/purchasing/orders/{bought['id']}/issue", headers=h)
    assert issued.status_code == 200, issued.text

    lines = [{"po_item_id": i["id"], "received_qty": i["quantity"], "accepted_qty": i["quantity"]} for i in bought["items"]]
    if screen != "restaurant":
        for line in lines:
            line["rejected_qty"] = 0
            if screen == "retail-batch":
                line["batch_number"] = "MKT-001"
    label = "Market run" if screen == "restaurant" else "Market list"
    grn = await ac.post(
        "/api/v1/purchasing/grn", headers=h, json={"purchase_order_id": bought["id"], "notes": label, "items": lines}
    )
    assert grn.status_code == 200, grn.text
    assert await stock() == before + 4

    paid = await ac.post(
        f"/api/v1/suppliers/{seller['id']}/payments",
        headers=h,
        json={
            "supplier_id": seller["id"],
            "amount": bought["total_amount"],
            "payment_method": method,
            "purchase_order_id": bought["id"],
            "reference": label,
        },
    )
    assert paid.status_code == 200, paid.text
    done = (await ac.get(f"/api/v1/purchasing/orders/{bought['id']}", headers=h)).json()["data"]
    assert done["status"] == "received"
    owed = (await ac.get(f"/api/v1/suppliers/{seller['id']}", headers=h)).json()["data"]["balance"]
    assert owed == 0


async def test_a_user_who_cannot_pay_is_told_so_and_can_receive_only(client, db_session):
    ac, seed = client
    admin = await _admin(ac, seed)
    assert (await ac.get("/api/v1/me", headers=admin)).json()["data"]["can_pay_suppliers"] is True

    role = await ac.post(
        "/api/v1/roles",
        headers=admin,
        json={"key": "buyer", "label": "Market buyer", "permissions": {"purchasing": ["read", "write"], "suppliers": ["read", "write"]}},
    )
    assert role.status_code == 200, role.text
    db_session.add(
        m.User(
            tenant_id=seed["t1"].id,
            email="buyer@alpha.example.com",
            full_name="Alpha Buyer",
            password_hash=hash_password("SecurePass123!"),
            role="buyer",
            email_verified=True,
            permissions={"purchasing": ["read", "write"], "suppliers": ["read", "write"]},
        )
    )
    await db_session.commit()
    buyer = await auth_headers(ac, email="buyer@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get("/api/v1/me", headers=buyer)).json()["data"]["can_pay_suppliers"] is False

    seller = (await ac.post("/api/v1/suppliers", headers=buyer, json={"name": "Agbogbloshie Market"})).json()["data"]
    po = (
        await ac.post(
            "/api/v1/purchasing/orders",
            headers=buyer,
            json={"supplier_id": seller["id"], "notes": "Market list",
                  "items": [{"product_id": seed["p1"].id, "quantity": 2, "unit_price": 8, "tax_rate": 0}]},
        )
    ).json()["data"]
    assert (await ac.post(f"/api/v1/purchasing/orders/{po['id']}/issue", headers=buyer)).status_code == 200
    grn = await ac.post(
        "/api/v1/purchasing/grn",
        headers=buyer,
        json={"purchase_order_id": po["id"], "notes": "Market list",
              "items": [{"po_item_id": po["items"][0]["id"], "received_qty": 2, "accepted_qty": 2}]},
    )
    assert grn.status_code == 200, grn.text
    payment = {"supplier_id": seller["id"], "amount": 16, "payment_method": "cash", "purchase_order_id": po["id"]}
    assert (await ac.post(f"/api/v1/suppliers/{seller['id']}/payments", headers=buyer, json=payment)).status_code == 403

    # The money stays owing, shows on the payables list, and someone who can pay clears it.
    assert (await ac.get(f"/api/v1/suppliers/{seller['id']}", headers=admin)).json()["data"]["balance"] == 16
    aging = (await ac.get("/api/v1/credit/aging?kind=payable", headers=admin)).text
    assert seller["id"] in aging
    assert (await ac.post(f"/api/v1/suppliers/{seller['id']}/payments", headers=admin, json=payment)).status_code == 200
    assert (await ac.get(f"/api/v1/suppliers/{seller['id']}", headers=admin)).json()["data"]["balance"] == 0


async def test_market_list_prints_on_80mm_receipt_paper(client):
    ac, seed = client
    h = await _admin(ac, seed)
    seller = (await ac.post("/api/v1/suppliers", headers=h, json={"name": "Makola Market"})).json()["data"]
    po = (
        await ac.post(
            "/api/v1/purchasing/orders",
            headers=h,
            json={
                "supplier_id": seller["id"],
                "items": [{"product_id": seed["p1"].id, "quantity": 3, "unit_price": 7.5, "tax_rate": 0}],
                "notes": "Market list: <fresh> only",
            },
        )
    ).json()["data"]
    url = f"/api/v1/purchasing/orders/{po['id']}/market-list"
    slip = await ac.get(url, headers=h, params={"paper": " 80MM "})
    assert slip.status_code == 200, slip.text
    for part in ("size:80mm auto", "Makola Market", seed["p1"].name, "Qty 3", "Est price GHS 7.50", "Price paid ___", "GHS 22.50", "&lt;fresh&gt; only"):
        assert part in slip.text, part
    assert "<button" not in slip.text and "<table" not in slip.text
    assert (await ac.get(url, headers=h)).text == (await ac.get(url, headers=h, params={"paper": "a4"})).text
    for bad in ("", "a5", "58mm"):
        assert (await ac.get(url, headers=h, params={"paper": bad})).status_code == 422, bad


def test_receipt_printer_button_is_on_both_purchasing_screens():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "frontend"
    dash = root / "app" / "(dashboard)"
    assert "on receipt printer`}" in (dash / "purchasing" / "MarketListPanel.tsx").read_text(encoding="utf-8")
    assert 'aria-label="Print market list on receipt printer"' in (dash / "restaurant" / "purchasing" / "page.tsx").read_text(encoding="utf-8")
    assert "market-list?paper=80mm" in (root / "lib" / "marketListSlip.ts").read_text(encoding="utf-8")
