"""Phase 6: upload scanning and quarantine, cross-company attacks (reads and writes), owner-only routes."""

from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from sqlalchemy import select

from app import models as m
from app import upload_scan as scan
from app.main import app
from tests.conftest import auth_headers

UUID0 = "00000000-0000-4000-8000-000000000000"


def _png(extra: bytes = b"") -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (4, 4), (10, 120, 30)).save(buf, format="PNG")
    return buf.getvalue() + extra


# --- scanner ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("data,ctype,code", [
    (_png(scan.EICAR), "image/png", "malware_signature"),
    (b"MZ\x90\x00" + b"\0" * 64, "image/png", "executable"),
    (b"#!/bin/sh\nrm -rf /", "image/png", "executable"),
    (_png(b"<?php system($_GET['c']); ?>"), "image/png", "polyglot"),
    (_png(b"<script>alert(1)</script>"), "image/png", "polyglot"),
    (b"%PDF-1.4\n1 0 obj << /OpenAction << /S /JavaScript /JS (app.alert(1)) >> >>", "application/pdf", "pdf_active_content"),
    (b"%PDF-1.4\n1 0 obj << /Type /EmbeddedFile >>", "application/pdf", "pdf_active_content"),
])
def test_dangerous_files_are_found(data, ctype, code):
    finding = scan.scan_bytes(data, ctype)
    assert finding is not None and finding.code == code


def test_normal_files_pass():
    assert scan.scan_bytes(_png(), "image/png") is None
    assert scan.scan_bytes(b"%PDF-1.4\n1 0 obj << /Type /Page >>\n%%EOF", "application/pdf") is None


@pytest.mark.asyncio
async def test_bad_logo_upload_is_refused_quarantined_and_reported(client, db_session, tmp_path):
    ac, _ = client
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    bad = await ac.post("/api/v1/tenants/me/logo", headers=admin, files={"file": ("logo.png", _png(scan.EICAR), "image/png")})
    assert bad.status_code == 400 and "security check" in bad.text
    media = Path(__import__("app.storage", fromlist=["x"]).media_root())
    quarantined = list((media / "_quarantine").glob("*.bin"))
    assert len(quarantined) == 1 and not list(media.glob("*/logo/*"))
    db_session.expire_all()
    ev = (await db_session.execute(select(m.SecurityEvent).where(m.SecurityEvent.category == "malicious_upload"))).scalars().one()
    assert ev.severity == "high" and ev.endpoint == "/api/v1/tenants/me/logo" and ev.ip_address
    assert len((await db_session.execute(select(m.SecurityAlert))).scalars().all()) == 1
    good = await ac.post("/api/v1/tenants/me/logo", headers=admin, files={"file": ("logo.png", _png(), "image/png")})
    assert good.status_code == 200, good.text


# --- cross-company ---------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_forged_company_header_is_refused_and_probing_escalates(client, db_session):
    ac, seed = client
    t2_id = seed["t2"].id
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    forged = {**admin, "X-Tenant-ID": t2_id}
    for _ in range(3):
        assert (await ac.get("/api/v1/products", headers=forged)).status_code == 403
    db_session.expire_all()
    evs = (await db_session.execute(select(m.SecurityEvent).where(m.SecurityEvent.category == "cross_tenant").order_by(m.SecurityEvent.created_at))).scalars().all()
    assert [e.severity for e in evs] == ["medium", "medium", "critical"]
    assert t2_id not in " ".join(e.reason for e in evs)  # the other company's id is never written in full
    assert len((await db_session.execute(select(m.SecurityAlert))).scalars().all()) == 1


@pytest.mark.asyncio
async def test_company_a_cannot_change_company_b_records(client, db_session):
    ac, seed = client
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    p2, party2, inv2, sup2 = seed["p2"].id, seed["party2"].id, seed["inv2"].id, seed["supplier2"].id
    t1_id = seed["t1"].id
    attempts = [
        ("PATCH", f"/api/v1/products/{p2}", {"name": "HACKED"}),
        ("PATCH", f"/api/v1/customers/{party2}", {"name": "HACKED"}),
        ("POST", f"/api/v1/sales/invoices/{inv2}/cancel", {"reason": "hostile cancel attempt"}),
        ("POST", f"/api/v1/inventory/adjust/{p2}", {"quantity": 5, "reason": "found"}),
        ("POST", "/api/v1/sales/invoices", {"customer_id": party2, "items": [{"product_id": p2, "quantity": 1, "unit_price": 1}]}),
        ("POST", "/api/v1/purchasing/orders", {"supplier_id": sup2, "items": [{"product_id": p2, "quantity": 1, "unit_price": 1}]}),
    ]
    for method, path, body in attempts:
        r = await ac.request(method, path, headers=admin, json=body)
        assert r.status_code in (403, 404), (method, path, r.status_code, r.text[:200])  # refused as "not yours", not just a bad body
    db_session.expire_all()
    assert (await db_session.get(m.Product, p2)).name != "HACKED"
    assert (await db_session.get(m.Party, party2)).name != "HACKED"
    assert (await db_session.get(m.SalesInvoice, inv2)).status == "draft"
    assert (await db_session.execute(select(m.SalesInvoice).where(m.SalesInvoice.tenant_id == t1_id, m.SalesInvoice.customer_id == party2))).scalars().all() == []


@pytest.mark.asyncio
async def test_a_company_admin_reaches_no_owner_route(client):
    ac, seed = client
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    bad = []
    for path, item in app.openapi()["paths"].items():
        if not path.startswith("/api/v1/platform"):
            continue
        url = re.sub(r"\{[^}]+\}", UUID0, path)
        for method in item:
            if method.upper() not in {"GET", "POST", "PATCH", "PUT", "DELETE"}:
                continue
            r = await ac.request(method.upper(), url, headers=admin, json={} if method.upper() != "GET" else None)
            if r.status_code < 400:
                bad.append((method.upper(), path, r.status_code))
    assert bad == [], bad
