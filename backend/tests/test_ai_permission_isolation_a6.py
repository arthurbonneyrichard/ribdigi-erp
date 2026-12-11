"""AI endpoints must not widen what a role can already see.

A role that holds `ai:read` but not the underlying module (e.g. an inventory officer
has no expenses/sales/credit access) must not read that module's figures through AI.
"""

from __future__ import annotations

import pytest

from app import models as m
from app.rbac import permissions_for_role
from app.security import hash_password
from tests.conftest import auth_headers


@pytest.mark.asyncio
async def test_ai_does_not_bypass_module_permissions(client, db_session):
    ac, seed = client
    role = "inventory_officer"
    perms = permissions_for_role(role)
    assert "ai" in perms and "expenses" not in perms and "sales" not in perms and "credit" not in perms
    db_session.add(m.User(tenant_id=seed["t1"].id, email="inv@alpha.example.com", full_name="Inv Officer",
                          password_hash=hash_password("SecurePass123!"), role=role, email_verified=True,
                          permissions=perms, totp_enabled=False))
    await db_session.commit()
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    inv = await auth_headers(ac, email="inv@alpha.example.com", tenant_slug="alpha")

    exp = await ac.post("/api/v1/expenses", headers=admin, json={
        "category": "Utilities", "description": "Secret payroll bonus", "amount": 4321, "payment_method": "cash"})
    assert exp.status_code == 200, exp.text

    # the officer cannot read these modules directly ...
    assert (await ac.get("/api/v1/expenses", headers=inv)).status_code == 403
    assert (await ac.get("/api/v1/customers", headers=inv)).status_code == 403

    # ... so AI must refuse too, or at least not return their data
    leaks = []
    for method, url, body in [
        ("GET", "/api/v1/ai/expenses/analysis", None),
        ("GET", "/api/v1/ai/sales/analysis", None),
        ("POST", "/api/v1/ai/customer/assist", {}),
    ]:
        r = await ac.request(method, url, headers=inv, **({"json": body} if body is not None else {}))
        assert r.status_code < 500, (url, r.status_code)
        if r.status_code < 300:
            leaks.append((url, r.status_code))
    assert not leaks, f"AI endpoints returned data the role cannot read directly: {leaks}"

    ins = await ac.get("/api/v1/ai/insights", headers=inv)
    if ins.status_code == 200:
        kinds = {sg["kind"] for sg in ins.json()["data"]["signals"]}
        assert not kinds & {"expense_anomaly", "sales_spike", "sales_drop"}, kinds
        assert "4321" not in ins.text and "Secret payroll bonus" not in ins.text

    # an admin with the modules still gets the AI endpoints
    for url in ("/api/v1/ai/expenses/analysis", "/api/v1/ai/sales/analysis"):
        assert (await ac.get(url, headers=await auth_headers(ac, email="mgr@alpha.example.com", tenant_slug="alpha"))).status_code == 200, url


@pytest.mark.asyncio
async def test_ai_report_generator_needs_reports_access(client, db_session):
    """ai:write alone must not unlock the report generator that /reports/export gates on reports:read."""
    ac, seed = client
    db_session.add(m.User(tenant_id=seed["t1"].id, email="aiw@alpha.example.com", full_name="AI Writer",
                          password_hash=hash_password("SecurePass123!"), role="cashier", email_verified=True,
                          permissions={**permissions_for_role("cashier"), "ai": ["read", "write"]}, totp_enabled=False))
    await db_session.commit()
    aiw = await auth_headers(ac, email="aiw@alpha.example.com", tenant_slug="alpha")
    await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    assert (await ac.get("/api/v1/reports/export?report_type=expenses_summary&format=csv", headers=aiw)).status_code == 403
    for url in ("/api/v1/ai/reports/generate", "/api/v1/ai/reports/export"):
        r = await ac.post(url, headers=aiw, json={"report_type": "expenses_summary", "format": "csv"})
        assert r.status_code == 403, (url, r.status_code, r.text[:150])
    ok = await ac.post("/api/v1/ai/reports/generate",
                       headers=await auth_headers(ac, email="mgr@alpha.example.com", tenant_slug="alpha"),
                       json={"report_type": "expenses_summary", "format": "csv"})
    assert ok.status_code == 200, ok.text


@pytest.mark.asyncio
async def test_document_analysis_hides_matches_the_caller_cannot_read(client, db_session, monkeypatch):
    from io import BytesIO

    from pypdf import PdfWriter

    from app import expense_ocr as ocr_svc

    ac, seed = client
    tid = seed["t1"].id
    supplier = m.Party(tenant_id=tid, kind="supplier", name="ACME Supplies Ltd", credit_limit=0)
    db_session.add(supplier)
    await db_session.flush()
    db_session.add(m.PurchaseOrder(tenant_id=tid, po_number="PO-ACME-99", supplier_id=supplier.id,
                                   status="sent", total_amount=999.00))
    db_session.add(m.User(tenant_id=tid, email="aiw2@alpha.example.com", full_name="AI Writer 2",
                          password_hash=hash_password("SecurePass123!"), role="cashier", email_verified=True,
                          permissions={**permissions_for_role("cashier"), "ai": ["read", "write"]}, totp_enabled=False))
    await db_session.commit()
    sample = "Vendor: ACME Supplies Ltd\nPurchase Order PO-ACME-99\nTotal: GHS 250.50\n"
    monkeypatch.setattr(ocr_svc, "extract_text", lambda media: (sample, "pdf"))
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    buf = BytesIO()
    w.write(buf)

    async def analyze(email):
        h = await auth_headers(ac, email=email, tenant_slug="alpha")
        h = {k: v for k, v in h.items() if k.lower() != "content-type"}
        r = await ac.post("/api/v1/ai/documents/analyze", headers=h,
                          files={"file": ("d.pdf", buf.getvalue(), "application/pdf")}, data={"document_type": "invoice"})
        assert r.status_code == 200, r.text
        return r.json()["data"]

    full = await analyze("mgr@alpha.example.com")
    assert full["matches"]["purchase_orders"], "manager should still see PO matches"
    assert any(p["kind"] == "supplier" for p in full["matches"]["parties"])

    limited = await analyze("aiw2@alpha.example.com")
    assert limited["extracted"]["amount"] == 250.5  # OCR itself still works
    assert limited["matches"]["purchase_orders"] == []
    assert not any(p["kind"] == "supplier" for p in limited["matches"]["parties"])
    assert "999" not in str(limited["discrepancies"]) and "PO-ACME-99" not in str(limited["discrepancies"])
