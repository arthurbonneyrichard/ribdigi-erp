"""Customer and supplier import: check first, all or nothing, undo only what is unused."""

from __future__ import annotations

import asyncio
import io
import json
import os

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, select

from app import models as m
from app import party_import as svc
from tests.conftest import auth_headers
from tests.test_ledger_reconciliation_a1 import _admin

GOOD = (
    "Customer Name,Mobile,E-mail,Code,Credit Limit,Notes\n"
    'Ama Mensah,024 123 4567,ama@example.com,IMP-1,"1,500",vip\n'
    "Kofi Boateng,+233 20 111 2222,kofi@example.com,IMP-2,0,\n"
)


def _file(text: str, name: str = "list.csv"):
    return {"file": (name, text.encode(), "text/csv")}


async def _send(ac, headers, text, *, kind="customers", commit=False, data=None, dup=False):
    return await ac.post(
        f"/api/v1/imports/{kind}?dry_run={'false' if commit else 'true'}"
        f"&include_duplicates={'true' if dup else 'false'}",
        headers=headers, files=_file(text), data={"country_code": "+233", **(data or {})})


async def _count(db, tenant_id, kind="customer") -> int:
    await db.rollback()
    return (await db.execute(select(func.count()).select_from(m.Party).where(
        m.Party.tenant_id == tenant_id, m.Party.kind == kind))).scalar_one()


@pytest.mark.asyncio
async def test_check_saves_nothing_then_import_creates_and_books_stay_clean(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    before = await _count(db_session, tenant_id)
    checked = await _send(ac, headers, GOOD)
    assert checked.status_code == 200, checked.text
    report = checked.json()["data"]
    assert report["can_import"] and report["ready"] == 2, report
    assert report["columns"]["phone"] == "Mobile" and report["ignored_columns"] == ["Notes"]
    assert await _count(db_session, tenant_id) == before

    done = await _send(ac, headers, GOOD, commit=True)
    assert done.status_code == 200, done.text
    assert done.json()["data"]["created_count"] == 2
    assert await _count(db_session, tenant_id) == before + 2
    ama = (await db_session.execute(select(m.Party).where(m.Party.code == "IMP-1"))).scalar_one()
    assert ama.phone == "+233241234567" and float(ama.credit_limit) == 1500 and float(ama.balance) == 0

    health = await ac.get("/api/v1/integrity/check", headers=headers)
    assert health.json()["data"]["errors"] == 0, health.text
    again = await _send(ac, headers, GOOD, commit=True)
    assert again.status_code == 409 and again.json()["detail"]["code"] == "IMPORT_ALREADY_DONE"


@pytest.mark.asyncio
async def test_bad_rows_are_named_and_nothing_is_imported(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    before = await _count(db_session, tenant_id)
    text = ("name,phone,email,code,profile_type\n"
            "Good Shop,+233241110000,,Z1,\n"
            "Bad Phone,0241110001,,Z2,\n"
            ",+233241110002,,Z3,\n"
            "Bad Mail,,not-an-email,Z4,\n"
            "Twice,,,Z1,\n"
            "Wrong Type,,,Z6,trade\n")
    checked = await ac.post("/api/v1/imports/customers", headers=headers, files=_file(text))
    rows = {r["row"]: r["errors"] for r in checked.json()["data"]["rows"]}
    assert not rows[2]
    assert "country code" in rows[3][0]
    assert rows[4] == ["name: missing"]
    assert rows[5][0].startswith("email")
    assert "also on row 2" in rows[6][0]
    assert "profile_type" in rows[7][0]
    refused = await ac.post("/api/v1/imports/customers?dry_run=false", headers=headers, files=_file(text))
    assert refused.status_code == 400
    assert await _count(db_session, tenant_id) == before


@pytest.mark.asyncio
async def test_likely_duplicates_are_skipped_unless_asked_for(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    assert (await ac.post("/api/v1/customers", headers=headers,
                          json={"name": "Old Friend", "code": "OLD-1"})).status_code == 200
    before = await _count(db_session, tenant_id)
    used = await _send(ac, headers, "name,code\nSomeone,OLD-1\n")
    assert "already used" in used.json()["data"]["rows"][0]["errors"][0]
    text = "name\nold friend\nBrand New\n"
    assert (await _send(ac, headers, text)).json()["data"]["possible_duplicates"] == 1
    done = await _send(ac, headers, text, commit=True)
    assert done.json()["data"]["created_count"] == 1 and done.json()["data"]["skipped_count"] == 1
    everything = await _send(ac, headers, "name\nOld Friend\n", commit=True)
    assert everything.json()["detail"]["code"] == "IMPORT_NOTHING_NEW"
    forced = await _send(ac, headers, "name\nOld Friend\n", commit=True, dup=True)
    assert forced.json()["data"]["created_count"] == 1
    assert await _count(db_session, tenant_id) == before + 2


@pytest.mark.asyncio
async def test_undo_removes_unused_records_and_refuses_used_ones(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    pid = seed["p1"].id
    before = await _count(db_session, tenant_id)
    batch = (await _send(ac, headers, GOOD, commit=True)).json()["data"]
    undone = await ac.post(f"/api/v1/imports/customers/batches/{batch['id']}/undo", headers=headers,
                           json={"reason": "Wrong spreadsheet"})
    assert undone.status_code == 200, undone.text
    assert undone.json()["data"]["status"] == "undone"
    assert await _count(db_session, tenant_id) == before
    twice = await ac.post(f"/api/v1/imports/customers/batches/{batch['id']}/undo", headers=headers,
                          json={"reason": "Again please"})
    assert twice.status_code == 409

    # The same file may come back once its import is undone.
    batch = (await _send(ac, headers, GOOD, commit=True)).json()["data"]
    await db_session.rollback()
    buyer = (await db_session.execute(select(m.Party.id).where(m.Party.code == "IMP-2"))).scalar_one()
    assert (await ac.post("/api/v1/inventory/stock-in", headers=headers,
                          json={"product_id": pid, "quantity": 5})).status_code == 200
    quote = await ac.post("/api/v1/sales/quotations", headers=headers, json={
        "customer_id": buyer, "items": [{"product_id": pid, "quantity": 1, "unit_price": 10}]})
    assert quote.status_code == 200, quote.text
    refused = await ac.post(f"/api/v1/imports/customers/batches/{batch['id']}/undo", headers=headers,
                            json={"reason": "Wrong spreadsheet"})
    assert refused.status_code == 409, refused.text
    detail = refused.json()["detail"]
    assert detail["code"] == "IMPORT_IN_USE" and detail["records"][0]["name"] == "Kofi Boateng", detail
    assert await _count(db_session, tenant_id) == before + 2
    history = (await ac.get("/api/v1/imports/customers/batches", headers=headers)).json()["data"]["items"]
    assert sorted(b["status"] for b in history) == ["committed", "undone"]


@pytest.mark.asyncio
async def test_suppliers_from_excel_and_templates(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    before = await _count(db_session, tenant_id, "supplier")
    book = Workbook()
    book.active.append(["Supplier Name", "Phone", "Type", "Payment Terms"])
    book.active.append(["Harbour Foods", "+233302000111", "manufacturer", 45.0])
    raw = io.BytesIO()
    book.save(raw)
    done = await ac.post("/api/v1/imports/suppliers?dry_run=false", headers=headers,
                         files={"file": ("s.xlsx", raw.getvalue(), "application/octet-stream")})
    assert done.status_code == 200, done.text
    assert await _count(db_session, tenant_id, "supplier") == before + 1
    row = (await db_session.execute(select(m.Party).where(m.Party.name == "Harbour Foods"))).scalar_one()
    assert row.profile_type == "manufacturer" and row.payment_terms_days == 45

    for kind in ("customers", "suppliers"):
        for fmt in ("csv", "xlsx"):
            got = await ac.get(f"/api/v1/imports/{kind}/template?format={fmt}", headers=headers)
            assert got.status_code == 200
            if fmt == "xlsx":
                heads = [c.value for c in load_workbook(io.BytesIO(got.content)).active[1]]
                assert "balance" not in heads and "name" in heads
            checked = await ac.post(f"/api/v1/imports/{kind}", headers=headers,
                                    files={"file": (f"t.{fmt}", got.content, "application/octet-stream")})
            assert checked.json()["data"]["can_import"], checked.text


@pytest.mark.asyncio
async def test_chosen_columns_and_bad_options(client):
    ac, seed = client
    headers = await _admin(ac, seed)
    text = "Who,Reach\nSea View,+233241110009\n"
    checked = await _send(ac, headers, text, data={"mapping": json.dumps({"name": "Who", "phone": "Reach"})})
    assert checked.json()["data"]["ready"] == 1, checked.text
    assert (await _send(ac, headers, text, data={"mapping": json.dumps({"name": "Nope"})})).status_code == 400
    assert (await _send(ac, headers, text, data={"mapping": json.dumps({"balance": "Who"})})).status_code == 422
    assert (await _send(ac, headers, text, data={"country_code": "233"})).status_code == 422


@pytest.mark.asyncio
async def test_permissions_and_company_walls(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    cashier = await auth_headers(ac, email="cashier@alpha.example.com", tenant_slug="alpha")
    assert (await _send(ac, cashier, GOOD, commit=True)).status_code == 403
    other = m.PartyImportBatch(tenant_id=seed["t2"].id, kind="customer", filename="x.csv", file_hash="0" * 64,
                               status="committed", record_ids=[], created_count=0, skipped_count=0)
    db_session.add(other)
    await db_session.commit()
    other_id = other.id
    got = await ac.post(f"/api/v1/imports/customers/batches/{other_id}/undo", headers=headers,
                        json={"reason": "Not mine"})
    assert got.status_code == 404
    listed = (await ac.get("/api/v1/imports/customers/batches", headers=headers)).json()["data"]["items"]
    assert all(b["id"] != other_id for b in listed)


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="needs Postgres")
@pytest.mark.asyncio
async def test_two_copies_of_one_upload_import_once_and_leave_the_company_row_free(client, db_session):
    ac, seed = client
    headers = await _admin(ac, seed)
    tenant_id = seed["t1"].id
    before = await _count(db_session, tenant_id)

    # Someone else holds the company row the way document numbering does; the import must not wait for it.
    await db_session.execute(
        select(m.Tenant.id).where(m.Tenant.id == tenant_id).with_for_update(key_share=True))
    results = await asyncio.wait_for(
        asyncio.gather(*[_send(ac, headers, "name\nOnly Once\n", commit=True) for _ in range(2)]), timeout=120)
    await db_session.rollback()
    assert sorted(r.status_code for r in results) == [200, 409], [r.text[:200] for r in results]
    assert await _count(db_session, tenant_id) == before + 1


def test_every_column_holding_a_party_id_is_checked_before_undo():
    checked = {(c.table.name, c.name) for c in svc.party_references()}
    missed = []
    for table in m.Base.metadata.sorted_tables:
        if table.name in ("party_contacts", "party_import_batches"):
            continue
        for column in table.columns:
            if column.name.endswith(("party_id", "customer_id", "supplier_id")) and not column.foreign_keys:
                if (table.name, column.name) not in checked:
                    missed.append(f"{table.name}.{column.name}")
    assert not missed, missed
