"""HRM permission matrix: what each role may read or change, by real API calls."""

from __future__ import annotations

import pytest

from app import models as m
from app.rbac import permissions_for_role
from app.security import hash_password
from tests.conftest import auth_headers, set_tenant_industry

ROLES = ["cashier", "hrm_employee", "hrm_officer", "hrm_payroll_officer", "hrm_auditor", "store_manager"]


async def _users(ac, db, seed):
    await set_tenant_industry(db, seed["t1"], "hrm")
    tid = seed["t1"].id
    seeded = {"cashier": "cashier@alpha.example.com", "store_manager": "mgr@alpha.example.com"}
    for role in ROLES:
        if role in seeded:
            continue
        db.add(m.User(tenant_id=tid, email=f"{role}@alpha.example.com", full_name=f"{role} user",
                      password_hash=hash_password("SecurePass123!"), role=role, email_verified=True,
                      permissions=permissions_for_role(role), totp_enabled=False))
    await db.commit()
    out = {"admin": await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")}
    for role in ROLES:
        out[role] = await auth_headers(ac, email=seeded.get(role, f"{role}@alpha.example.com"), tenant_slug="alpha")
    return out


@pytest.mark.asyncio
async def test_hrm_roles_see_only_what_their_job_allows(client, db_session):
    ac, seed = client
    h = await _users(ac, db_session, seed)
    emp = (await ac.post("/api/v1/hrm/employees", headers=h["admin"], json={
        "full_name": "Matrix Person", "hired_on": "2024-01-15", "basic_salary": 3000, "allowances": 500})).json()["data"]
    run = (await ac.post("/api/v1/hrm/payroll", headers=h["admin"], json={"period": "2026-10"})).json()["data"]
    slip_id = run["slips"][0]["id"]
    assert (await ac.post(f"/api/v1/hrm/payroll/{run['id']}/approve", headers=h["admin"])).status_code == 200

    def call(role, method, url, body=None):
        return ac.request(method, url, headers=h[role], **({"json": body} if body is not None else {}))

    probes = {
        # name: (method, url, body)
        "list_staff": ("GET", "/api/v1/hrm/employees", None),
        "read_salary": ("GET", f"/api/v1/hrm/employees/{emp['id']}/salary", None),
        "list_payroll": ("GET", "/api/v1/hrm/payroll", None),
        "create_payroll": ("POST", "/api/v1/hrm/payroll", {"period": "2026-11"}),
        "approve_payroll": ("POST", f"/api/v1/hrm/payroll/{run['id']}/approve", None),
        "pay_payroll": ("POST", f"/api/v1/hrm/payroll/{run['id']}/pay", {"what": "staff", "method": "bank_transfer"}),
        "payslip_pdf": ("GET", f"/api/v1/hrm/payslips/{slip_id}/pdf", None),
        "hire_no_pay": ("POST", "/api/v1/hrm/employees", {"full_name": "Plain Hire", "hired_on": "2024-01-15"}),
        "hire": ("POST", "/api/v1/hrm/employees", {"full_name": "Rogue Hire", "hired_on": "2024-01-15", "basic_salary": 9999}),
    }
    # expected: True = allowed (2xx), False = refused (401/403/404 – never 2xx, never 5xx)
    expect = {
        "cashier":             dict(list_staff=False, read_salary=False, list_payroll=False, create_payroll=False,
                                    approve_payroll=False, pay_payroll=False, payslip_pdf=False, hire=False, hire_no_pay=False),
        "hrm_employee":        dict(list_staff=False, read_salary=False, list_payroll=False, create_payroll=False,
                                    approve_payroll=False, pay_payroll=False, payslip_pdf=False, hire=False, hire_no_pay=False),
        "hrm_officer":         dict(list_staff=True,  read_salary=False, list_payroll=False, create_payroll=False,
                                    approve_payroll=False, pay_payroll=False, payslip_pdf=False, hire=False, hire_no_pay=True),  # officers cannot set pay
        "hrm_payroll_officer": dict(list_staff=True,  read_salary=True,  list_payroll=True,  create_payroll=True,
                                    approve_payroll=False, pay_payroll=False, payslip_pdf=True,  hire=None, hire_no_pay=None),
        "hrm_auditor":         dict(list_staff=True,  read_salary=True,  list_payroll=True,  create_payroll=False,
                                    approve_payroll=False, pay_payroll=False, payslip_pdf=True,  hire=False, hire_no_pay=False),
        "store_manager":       dict(list_staff=True,  read_salary=False, list_payroll=False, create_payroll=False,
                                    approve_payroll=False, pay_payroll=False, payslip_pdf=False, hire=None, hire_no_pay=None),
    }
    wrong = []
    for role, wants in expect.items():
        for name, want in wants.items():
            method, url, body = probes[name]
            r = await call(role, method, url, body)
            assert r.status_code < 500, (role, name, r.status_code, r.text[:120])
            ok = r.status_code < 300
            if want is None:  # judgement call (documented in the report), only refuse a server error
                continue
            if ok != want:
                wrong.append((role, name, "allowed" if ok else "refused", r.status_code))
    assert not wrong, wrong

    # nobody but HR sees salary figures inside the staff list
    staff = (await ac.get("/api/v1/hrm/employees", headers=h["hrm_officer"])).json()["data"]
    assert all("basic_salary" not in row or row["basic_salary"] in (None, 0) for row in staff), staff[:1]

    # own-file endpoint never exposes another person's record
    for role in ROLES:
        r = await call(role, "GET", "/api/v1/hrm/me")
        assert r.status_code in (200, 404), (role, r.status_code)  # 404 = this login has no HR file yet
        if r.status_code == 200:
            assert "Matrix Person" not in r.text, role
