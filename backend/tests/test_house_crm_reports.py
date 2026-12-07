"""Management figures: seeded records, exact numbers."""

from __future__ import annotations

from datetime import datetime, timedelta

from app import models as m
from app.house_crm_contacts import utcnow
from tests.test_house_crm import CRM, _deliver, _inbound, _member, _only_conversation, data, meta, world  # noqa: F401


async def test_the_report_counts_what_happened_and_hides_what_a_role_may_not_see(world):
    ac, db, house, owner, number, meta_, _seed = world
    agent_id, agent = await _member(ac, owner, "agent1", "crm_support")
    sales_id, sales = await _member(ac, owner, "sales1", "crm_sales")
    _, manager = await _member(ac, owner, "boss1", "crm_manager")
    _, supervisor = await _member(ac, owner, "lead1", "crm_supervisor")

    # One chat: a customer writes, the agent answers.
    data(await _deliver(ac, _inbound("233241112222")))
    thread = await _only_conversation(ac, owner)
    data(await ac.patch(f"{CRM}/conversations/{thread['id']}", headers=owner, json={"assignee_id": agent_id}))
    data(await ac.post(f"{CRM}/conversations/{thread['id']}/messages", headers=agent, json={"client_ref": "report-reply-1", "text": "Hello"}))

    # One quotation of 1,000 accepted.
    item = data(await ac.post(f"{CRM}/quote-items", headers=sales, json={"name": "Support contract", "price": 1000}))
    quote = data(await ac.post(f"{CRM}/quotations", headers=sales, json={"contact_id": thread["contact_id"], "lines": [{"product_id": item["id"], "quantity": 1, "tax_rate": 0}]}))
    data(await ac.post(f"{CRM}/quotations/{quote['id']}/decision", headers=sales, json={"accept": True}))

    # Two resolved tickets: one inside its deadline, one late. One more still open and urgent.
    now = utcnow()
    for n, (hours_late, rating) in enumerate([(-1, 5), (2, 3)]):
        db.add(
            m.SupportTicket(
                reference=f"RPT-{n}", tenant_id=house.id, created_by=agent_id, subject="Printer", description="Printer", category="other", priority="normal", status="resolved",
                created_at=now - timedelta(hours=4), first_response_at=now - timedelta(hours=3), response_due_at=now, resolved_at=now - timedelta(minutes=1),
                resolved_by=agent_id, resolution_due_at=now - timedelta(minutes=1) - timedelta(hours=hours_late), satisfaction_rating=rating, updated_at=now,
            )
        )
    db.add(m.SupportTicket(reference="RPT-9", tenant_id=house.id, created_by=agent_id, subject="Down", description="Down", category="other", priority="urgent", status="new", created_at=now, updated_at=now))
    # A subscription payment inside the period and one long before it.
    account = m.TenantBillingAccount(tenant_id=house.id)
    db.add(account)
    await db.flush()
    for n, (amount, paid) in enumerate([(250, now), (999, now - timedelta(days=200))]):
        db.add(m.TenantBillingInvoice(tenant_id=house.id, account_id=account.id, idempotency_key=f"rpt-{n}", amount=amount, currency="GHS", status="paid", period_start=paid, period_end=paid, paid_at=paid))
    await db.commit()

    report = data(await ac.get(f"{CRM}/reports", headers=manager))
    assert (report["sales"]["quotations"], report["sales"]["quotation_value"], report["sales"]["closed_sales"], report["sales"]["closed_sales_value"]) == (1, 1000.0, 1, 1000.0)
    assert (report["support"]["new_tickets"], report["support"]["resolved"], report["support"]["open"], report["support"]["critical"]) == (3, 2, 1, 1)
    assert (report["support"]["sla_compliance"], report["support"]["satisfaction"], report["support"]["average_response_minutes"]) == (50.0, 4.0, 60.0)
    assert (report["whatsapp"]["incoming"], report["whatsapp"]["outgoing"], report["whatsapp"]["handled_by_staff"]) == (1, 1, 1)
    assert report["whatsapp"]["average_response_minutes"] is not None
    assert report["revenue"]["subscriptions"] == [{"currency": "GHS", "amount": 250.0}]
    people = {p["name"]: p for p in report["staff"]}
    agent_row = next(p for p in report["staff"] if p["id"] == agent_id)
    assert (agent_row["tickets_resolved"], agent_row["satisfaction"]) == (2, 4.0)
    assert next(p for p in report["staff"] if p["id"] == sales_id)["sales_closed"] == 1
    assert people

    one = data(await ac.get(f"{CRM}/reports?person={agent_id}", headers=manager))
    assert one["revenue"] is None and one["whatsapp"]["incoming"] is None and one["whatsapp"]["outgoing"] == 1
    assert one["sales"]["quotations"] == 0 and [p["id"] for p in one["staff"]] == [agent_id]
    # A supervisor sees the work but not the money.
    assert data(await ac.get(f"{CRM}/reports", headers=supervisor))["revenue"] is None
    assert (await ac.get(f"{CRM}/reports", headers=agent)).status_code == 403
    assert (await ac.get(f"{CRM}/reports?from=2026-01-02&to=2026-01-01", headers=manager)).status_code == 422
    assert (await ac.get(f"{CRM}/reports?from=2020-01-01&to=2026-01-01", headers=manager)).status_code == 422
    old = data(await ac.get(f"{CRM}/reports?from=2020-01-01&to=2020-01-31", headers=manager))
    assert old["support"]["resolved"] == 0 and old["whatsapp"]["incoming"] == 0 and old["revenue"]["subscriptions"] == []
