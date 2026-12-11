"""Cost centres, journal tags, centre results, budgets and budget-vs-actual."""

from __future__ import annotations

from datetime import date

import pytest

from app import models as m
from app.security import hash_password, permissions_for_role
from tests.conftest import auth_headers

CC = "/api/v1/accounting/cost-centres"


async def _admin(ac):
    return await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")


async def _accounts(ac, h):
    rows = (await ac.get("/api/v1/accounting/accounts", headers=h)).json()["data"]
    by_type: dict[str, dict] = {}
    for r in rows:
        by_type.setdefault(r["account_type"], r)
    return by_type


async def _journal(ac, h, *, debit_id, credit_id, amount, cc=None, when=None, expect=200):
    body = {
        "description": "Test entry",
        "lines": [
            {"account_id": debit_id, "debit": amount, **({"cost_centre_id": cc} if cc else {})},
            {"account_id": credit_id, "credit": amount, **({"cost_centre_id": cc} if cc else {})},
        ],
    }
    if when:
        body["entry_date"] = when
    r = await ac.post("/api/v1/accounting/journal-entries", headers=h, json=body)
    assert r.status_code == expect, r.text
    return r


@pytest.mark.asyncio
async def test_centre_crud_and_validation(client):
    ac, seed = client
    h = await _admin(ac)
    made = await ac.post(CC, headers=h, json={"code": "kitchen", "name": "Main kitchen", "kind": "cost"})
    assert made.status_code == 200, made.text
    assert made.json()["data"]["code"] == "KITCHEN"
    assert (await ac.post(CC, headers=h, json={"code": "KITCHEN", "name": "Dup"})).status_code == 409
    assert (await ac.post(CC, headers=h, json={"code": "a b", "name": "Bad"})).status_code == 422
    assert (await ac.post(CC, headers=h, json={"code": "X1", "name": "!!!"})).status_code == 400
    assert (await ac.post(CC, headers=h, json={"code": "X2", "name": "Ok", "kind": "weird"})).status_code == 422
    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    assert (await ac.post(CC, headers=cashier, json={"code": "Z", "name": "Nope"})).status_code == 403
    off = await ac.patch(f"{CC}/{made.json()['data']['id']}", headers=h, json={"is_active": False})
    assert off.json()["data"]["is_active"] is False
    assert [r["code"] for r in (await ac.get(f"{CC}?status=inactive", headers=h)).json()["data"]] == ["KITCHEN"]
    assert (await ac.get(f"{CC}?status=active", headers=h)).json()["data"] == []


@pytest.mark.asyncio
async def test_tagged_journals_feed_centre_result_and_books_stay_balanced(client):
    ac, seed = client
    h = await _admin(ac)
    acc = await _accounts(ac, h)
    expense, income, asset = acc["expense"], acc["income"], acc["asset"]
    cc = (await ac.post(CC, headers=h, json={"code": "BAR", "name": "Bar", "kind": "profit"})).json()["data"]["id"]

    await _journal(ac, h, debit_id=asset["id"], credit_id=income["id"], amount=500, cc=cc)   # bar sales
    await _journal(ac, h, debit_id=expense["id"], credit_id=asset["id"], amount=120, cc=cc)  # bar costs
    await _journal(ac, h, debit_id=expense["id"], credit_id=asset["id"], amount=900)         # untagged
    # Unknown / junk centre ids are refused and nothing is posted.
    await _journal(ac, h, debit_id=expense["id"], credit_id=asset["id"], amount=1, cc="00000000-0000-4000-8000-000000000000", expect=404)
    await _journal(ac, h, debit_id=expense["id"], credit_id=asset["id"], amount=1, cc="junk", expect=422)

    s = (await ac.get(f"{CC}/{cc}/summary", headers=h)).json()["data"]
    assert s["income"] == 500 and s["expense"] == 120 and s["result"] == 380
    assert {ln["code"] for ln in s["lines"]} == {income["code"], expense["code"]}

    # Switched-off centres cannot be tagged any more.
    await ac.patch(f"{CC}/{cc}", headers=h, json={"is_active": False})
    await _journal(ac, h, debit_id=expense["id"], credit_id=asset["id"], amount=1, cc=cc, expect=409)

    tb = (await ac.get("/api/v1/accounting/trial-balance", headers=h)).json()["data"]
    assert tb["total_debit"] == pytest.approx(tb["total_credit"])
    assert (await ac.get(f"{CC}/{cc}/summary?from_date=2026-12-31&to_date=2026-01-01", headers=h)).status_code == 422


@pytest.mark.asyncio
async def test_budget_vs_actual_company_and_centre(client):
    ac, seed = client
    h = await _admin(ac)
    acc = await _accounts(ac, h)
    expense, income, asset = acc["expense"], acc["income"], acc["asset"]
    year = date.today().year
    cc = (await ac.post(CC, headers=h, json={"code": "OPS", "name": "Operations"})).json()["data"]["id"]

    await _journal(ac, h, debit_id=expense["id"], credit_id=asset["id"], amount=300, cc=cc)
    await _journal(ac, h, debit_id=expense["id"], credit_id=asset["id"], amount=200)
    await _journal(ac, h, debit_id=asset["id"], credit_id=income["id"], amount=1000)

    flat = [100] * 12
    for body, expect in (
        ({"year": year, "account_id": expense["id"], "monthly": flat}, 200),
        ({"year": year, "account_id": expense["id"], "cost_centre_id": cc, "monthly": flat}, 200),
        ({"year": year, "account_id": income["id"], "monthly": [50] * 12}, 200),
        ({"year": year, "account_id": asset["id"], "monthly": flat}, 422),         # balance-sheet account
        ({"year": year, "account_id": expense["id"], "monthly": [1] * 11}, 422),
        ({"year": year, "account_id": expense["id"], "monthly": [-1] + [1] * 11}, 422),
        ({"year": year, "account_id": expense["id"], "monthly": ["x"] + [1] * 11}, 422),
    ):
        r = await ac.put("/api/v1/accounting/budgets", headers=h, json=body)
        assert r.status_code == expect, (body, r.text)

    # Saving the same year/account/centre again replaces, it does not duplicate.
    await ac.put("/api/v1/accounting/budgets", headers=h, json={"year": year, "account_id": expense["id"], "monthly": [110] * 12})
    listed = (await ac.get(f"/api/v1/accounting/budgets?year={year}", headers=h)).json()["data"]
    assert len(listed) == 3

    r = await ac.get(f"/api/v1/accounting/budget-vs-actual?year={year}&through_month=12", headers=h)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    by = {(i["account_id"], i["cost_centre_id"]): i for i in data["items"]}
    company_exp = by[(expense["id"], None)]
    assert company_exp["actual_ytd"] == 500 and company_exp["budget_ytd"] == 1320
    assert company_exp["variance"] == 820  # under budget on an expense is favourable
    centre_exp = by[(expense["id"], cc)]
    assert centre_exp["actual_ytd"] == 300 and centre_exp["budget_ytd"] == 1200
    inc = by[(income["id"], None)]
    assert inc["actual_ytd"] == 1000 and inc["budget_ytd"] == 600 and inc["variance"] == 400  # over on income is favourable
    only = (await ac.get(f"/api/v1/accounting/budget-vs-actual?year={year}&through_month=12&cost_centre_id={cc}", headers=h)).json()["data"]
    assert [i["cost_centre_id"] for i in only["items"]] == [cc]
    assert (await ac.get(f"/api/v1/accounting/budget-vs-actual?year={year}&through_month=13", headers=h)).status_code == 422


@pytest.mark.asyncio
async def test_centres_and_budgets_are_company_scoped(client, db_session):
    ac, seed = client
    h = await _admin(ac)
    acc = await _accounts(ac, h)
    cc = (await ac.post(CC, headers=h, json={"code": "MINE", "name": "Mine"})).json()["data"]["id"]
    bud = await ac.put("/api/v1/accounting/budgets", headers=h, json={"year": date.today().year, "account_id": acc["expense"]["id"], "monthly": [1] * 12})
    bid = bud.json()["data"]["id"]
    db_session.add(m.User(tenant_id=seed["t2"].id, email="admin@beta.example.com", full_name="Beta Admin",
                          password_hash=hash_password("SecurePass123!"), role="company_admin", email_verified=True,
                          permissions=permissions_for_role("company_admin"), totp_enabled=False))
    await db_session.commit()
    other = await auth_headers(ac, email="admin@beta.example.com", tenant_slug="beta")
    assert (await ac.get(CC, headers=other)).json()["data"] == []
    assert (await ac.patch(f"{CC}/{cc}", headers=other, json={"is_active": False})).status_code == 404
    assert (await ac.get(f"{CC}/{cc}/summary", headers=other)).status_code == 404
    assert (await ac.delete(f"/api/v1/accounting/budgets/{bid}", headers=other)).status_code == 404
    assert (await ac.get(f"/api/v1/accounting/budgets?year={date.today().year}", headers=other)).json()["data"] == []
    # Another company's centre cannot be used on a budget or a journal line.
    b_acc = await _accounts(ac, other)
    r = await ac.put("/api/v1/accounting/budgets", headers=other,
                     json={"year": date.today().year, "account_id": b_acc["expense"]["id"], "cost_centre_id": cc, "monthly": [1] * 12})
    assert r.status_code == 404
    await _journal(ac, other, debit_id=b_acc["expense"]["id"], credit_id=b_acc["asset"]["id"], amount=5, cc=cc, expect=404)
    assert (await ac.delete(f"/api/v1/accounting/budgets/{bid}", headers=h)).status_code == 200


@pytest.mark.asyncio
async def test_expense_cost_centre_tag_flows_to_journal_and_result(client):
    ac, seed = client
    h = await _admin(ac)
    cc = (await ac.post(CC, headers=h, json={"code": "KIT", "name": "Kitchen"})).json()["data"]["id"]
    ok = await ac.post("/api/v1/expenses", headers=h, json={"amount": 40, "category": "Supplies", "description": "Gas refill", "cost_centre_id": cc})
    assert ok.status_code == 200, ok.text
    assert ok.json()["data"]["cost_centre_id"] == cc
    untagged = await ac.post("/api/v1/expenses", headers=h, json={"amount": 15, "category": "Supplies", "description": "Mops"})
    assert untagged.json()["data"]["cost_centre_id"] is None
    # Junk and unknown centres are refused before anything is saved.
    assert (await ac.post("/api/v1/expenses", headers=h, json={"amount": 1, "category": "Supplies", "cost_centre_id": "junk"})).status_code == 422
    assert (await ac.post("/api/v1/expenses", headers=h, json={"amount": 1, "category": "Supplies", "cost_centre_id": "00000000-0000-4000-8000-000000000000"})).status_code == 404
    s = (await ac.get(f"{CC}/{cc}/summary", headers=h)).json()["data"]
    assert s["expense"] == 40 and s["result"] == -40  # only the tagged expense
    tb = (await ac.get("/api/v1/accounting/trial-balance", headers=h)).json()["data"]
    assert tb["total_debit"] == pytest.approx(tb["total_credit"])
    # A centre switched off later is refused for new expenses.
    await ac.patch(f"{CC}/{cc}", headers=h, json={"is_active": False})
    assert (await ac.post("/api/v1/expenses", headers=h, json={"amount": 1, "category": "Supplies", "cost_centre_id": cc})).status_code == 409


@pytest.mark.asyncio
async def test_sales_invoice_cost_centre_tags_revenue(client):
    ac, seed = client
    h = await _admin(ac)
    cc = (await ac.post(CC, headers=h, json={"code": "SHOP", "name": "Shop", "kind": "profit"})).json()["data"]["id"]
    body = {"customer_id": seed["party1"].id, "items": [{"product_id": seed["p1"].id, "quantity": 2, "unit_price": 50}]}
    assert (await ac.post("/api/v1/sales/invoices", headers=h, json={**body, "cost_centre_id": "junk"})).status_code == 422
    assert (await ac.post("/api/v1/sales/invoices", headers=h, json={**body, "cost_centre_id": "00000000-0000-4000-8000-000000000000"})).status_code == 404
    inv = await ac.post("/api/v1/sales/invoices", headers=h, json={**body, "cost_centre_id": cc})
    assert inv.status_code == 200, inv.text
    assert inv.json()["data"]["cost_centre_id"] == cc
    post = await ac.post(f"/api/v1/sales/invoices/{inv.json()['data']['id']}/post", headers=h, json={})
    assert post.status_code == 200, post.text
    s = (await ac.get(f"{CC}/{cc}/summary", headers=h)).json()["data"]
    assert s["income"] == 100                       # revenue only; tax and AR carry no tag
    tb = (await ac.get("/api/v1/accounting/trial-balance", headers=h)).json()["data"]
    assert tb["total_debit"] == pytest.approx(tb["total_credit"])


@pytest.mark.asyncio
async def test_pos_sale_and_payroll_cost_centre_tags(client, db_session):
    from tests.conftest import set_tenant_industry

    ac, seed = client
    await set_tenant_industry(db_session, seed["t1"], "retail")
    h = await _admin(ac)
    shop = (await ac.post(CC, headers=h, json={"code": "TILL", "name": "Till", "kind": "profit"})).json()["data"]["id"]
    hr = (await ac.post(CC, headers=h, json={"code": "HQ", "name": "Head office"})).json()["data"]["id"]

    # --- POS: junk/unknown refused, valid tag lands on revenue only.
    opened = await ac.post("/api/v1/pos/sessions/open", headers=h, json={"opening_cash": 10})
    assert opened.status_code == 200, opened.text
    sid = opened.json()["data"].get("session_id") or opened.json()["data"]["id"]
    item = {"product_id": seed["p1"].id, "quantity": 1, "unit_price": 40}
    base = {"session_id": sid, "payment_method": "cash", "items": [item]}
    assert (await ac.post("/api/v1/pos/sales", headers=h, json={**base, "cost_centre_id": "junk"})).status_code == 422
    assert (await ac.post("/api/v1/pos/sales", headers=h, json={**base, "cost_centre_id": "00000000-0000-4000-8000-000000000000"})).status_code == 404
    ok = await ac.post("/api/v1/pos/sales", headers=h, json={**base, "cost_centre_id": shop})
    assert ok.status_code == 200, ok.text
    s = (await ac.get(f"{CC}/{shop}/summary", headers=h)).json()["data"]
    assert s["income"] > 0

    # --- Payroll: the run's tag lands on wage cost lines.
    await set_tenant_industry(db_session, seed["t1"], "hrm")
    person = await ac.post("/api/v1/hrm/employees", headers=h,
                           json={"full_name": "Kojo Mensah", "hired_on": "2024-01-15", "basic_salary": 3000})
    assert person.status_code == 200, person.text
    assert (await ac.post("/api/v1/hrm/payroll", headers=h, json={"period": "2026-10", "cost_centre_id": "junk"})).status_code == 422
    run = await ac.post("/api/v1/hrm/payroll", headers=h, json={"period": "2026-10", "cost_centre_id": hr})
    assert run.status_code == 200, run.text
    assert (await ac.post(f"/api/v1/hrm/payroll/{run.json()['data']['id']}/approve", headers=h)).status_code == 200
    r = (await ac.get(f"{CC}/{hr}/summary", headers=h)).json()["data"]
    assert r["expense"] > 0 and r["income"] == 0
    tb = (await ac.get("/api/v1/accounting/trial-balance", headers=h)).json()["data"]
    assert tb["total_debit"] == pytest.approx(tb["total_credit"])


@pytest.mark.asyncio
async def test_purchase_invoice_tag_shows_as_stock_bought(client):
    ac, seed = client
    h = await _admin(ac)
    cc = (await ac.post(CC, headers=h, json={"code": "WH", "name": "Warehouse"})).json()["data"]["id"]
    sup = (await ac.post("/api/v1/suppliers", headers=h, json={"name": "Mill Supplies"})).json()["data"]["id"]
    body = {"supplier_id": sup, "items": [{"product_id": seed["p1"].id, "quantity": 4, "unit_price": 25}]}
    assert (await ac.post("/api/v1/purchasing/invoices", headers=h, json={**body, "cost_centre_id": "junk"})).status_code == 422
    assert (await ac.post("/api/v1/purchasing/invoices", headers=h, json={**body, "cost_centre_id": "00000000-0000-4000-8000-000000000000"})).status_code == 404
    inv = await ac.post("/api/v1/purchasing/invoices", headers=h, json={**body, "cost_centre_id": cc})
    assert inv.status_code == 200, inv.text
    assert inv.json()["data"]["cost_centre_id"] == cc
    ap = await ac.post(f"/api/v1/purchasing/invoices/{inv.json()['data']['id']}/approve", headers=h)
    assert ap.status_code == 200, ap.text
    s = (await ac.get(f"{CC}/{cc}/summary", headers=h)).json()["data"]
    assert s["purchases"] == 100 and s["expense"] == 0 and s["income"] == 0   # stock is not an expense yet
    tb = (await ac.get("/api/v1/accounting/trial-balance", headers=h)).json()["data"]
    assert tb["total_debit"] == pytest.approx(tb["total_credit"])
