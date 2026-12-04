"""Online store design: defaults, saving choices, clearing, validation and the public shop."""

from __future__ import annotations

import pytest

from app import ecommerce as ecom
from tests.test_ecommerce_r1 import _login_admin, _login_cashier, _seed_storefront

URL = "/api/v1/ecommerce/design"


@pytest.mark.asyncio
async def test_design_saves_clears_and_reaches_the_shop(client, db_session, seeded):
    ac, seed = client
    storefront, _wh, _store = await _seed_storefront(db_session, seed)
    shop = f"/api/v1/storefront/bootstrap?preview_token={storefront.preview_token}"
    admin = await _login_admin(ac)

    first = await ac.get(shop)
    assert first.status_code == 200, first.text
    assert first.json()["data"]["storefront"]["design"] == ecom.STORE_DESIGN_DEFAULTS

    saved = await ac.patch(
        URL,
        headers=admin,
        json={"primary": "#0c4a6e", "layout": "list", "show_stock": False, "headline": "Fresh deals"},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["primary"] == "#0C4A6E"

    more = await ac.patch(URL, headers=admin, json={"accent": "#0EA5E9", "layout": None})
    assert more.status_code == 200, more.text
    design = (await ac.get(shop)).json()["data"]["storefront"]["design"]
    assert (design["primary"], design["accent"], design["layout"]) == ("#0C4A6E", "#0EA5E9", "list")
    assert design["show_stock"] is False and design["headline"] == "Fresh deals"

    cleared = await ac.patch(URL, headers=admin, json={"primary": None, "headline": None})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["primary"] is None
    assert cleared.json()["data"]["headline"] is None
    assert cleared.json()["data"]["accent"] == "#0EA5E9"


@pytest.mark.asyncio
async def test_design_refuses_bad_values_and_other_people(client, db_session, seeded):
    ac, seed = client
    await _seed_storefront(db_session, seed)
    admin = await _login_admin(ac)
    for body in (
        {"primary": "red"},
        {"background": "#12345G"},
        {"font": "comic"},
        {"layout": ""},
        {"custom_css": "body{}"},
        {"headline": "http://bad.test"},
    ):
        res = await ac.patch(URL, headers=admin, json=body)
        assert res.status_code in (400, 422), (body, res.text)

    cashier = await _login_cashier(ac)
    assert (await ac.patch(URL, headers=cashier, json={"font": "serif"})).status_code == 403

    seed["t1"].industry = "restaurant"
    await db_session.commit()
    other = await _login_admin(ac)
    assert (await ac.patch(URL, headers=other, json={"font": "serif"})).status_code == 403


@pytest.mark.asyncio
async def test_own_templates_are_kept_replaced_deleted_and_private(client, db_session, seeded):
    ac, seed = client
    storefront, _wh, _store = await _seed_storefront(db_session, seed)
    shop = f"/api/v1/storefront/bootstrap?preview_token={storefront.preview_token}"
    admin = await _login_admin(ac)
    templates = f"{URL}/templates"

    await ac.patch(URL, headers=admin, json={"card_color": "#112233", "footer_color": "#445566", "headline": "Hello"})
    saved = await ac.post(templates, headers=admin, json={"name": "Weekend sale"})
    assert saved.status_code == 200, saved.text
    [first] = saved.json()["data"]
    assert first["look"]["card_color"] == "#112233" and "headline" not in first["look"]

    # Later design changes keep the saved templates; the same name replaces.
    await ac.patch(URL, headers=admin, json={"card_color": "#AABBCC"})
    again = await ac.post(templates, headers=admin, json={"name": "weekend SALE"})
    [only] = again.json()["data"]
    assert only["id"] == first["id"] and only["look"]["card_color"] == "#AABBCC"
    home = await ac.get("/api/v1/ecommerce", headers=admin)
    assert [t["name"] for t in home.json()["data"]["saved_templates"]] == ["weekend SALE"]
    public = await ac.get(shop)
    assert "saved_templates" not in public.text and "weekend SALE" not in public.text
    assert public.json()["data"]["storefront"]["design"]["footer_color"] == "#445566"

    for n in range(ecom.MAX_STORE_TEMPLATES - 1):
        assert (await ac.post(templates, headers=admin, json={"name": f"Look {n}"})).status_code == 200
    assert (await ac.post(templates, headers=admin, json={"name": "One too many"})).status_code == 409
    assert (await ac.post(templates, headers=admin, json={"name": "http://bad.test"})).status_code in (400, 422)

    cashier = await _login_cashier(ac)
    assert (await ac.delete(f"{templates}/{first['id']}", headers=cashier)).status_code == 403
    gone = await ac.delete(f"{templates}/{first['id']}", headers=admin)
    assert gone.status_code == 200, gone.text
    assert len(gone.json()["data"]) == ecom.MAX_STORE_TEMPLATES - 1
    assert (await ac.delete(f"{templates}/{first['id']}", headers=admin)).status_code == 404
