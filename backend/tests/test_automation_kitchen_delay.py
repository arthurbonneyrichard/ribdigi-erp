"""Automation: a kitchen/bar ticket that has waited too long raises one alert."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app import models as m
from tests.conftest import auth_headers

RULES = "/api/v1/automation/rules"


@pytest.mark.asyncio
async def test_delayed_ticket_rule_flags_only_old_open_tickets(client, db_session):
    ac, seed = client
    admin = await auth_headers(ac, email="admin@alpha.example.com", tenant_slug="alpha")
    tid = seed["t1"].id

    def order(num, status="sent"):
        return m.RestaurantOrder(tenant_id=tid, order_number=num, service_mode="dine_in", status=status,
                                 payment_method="cash", subtotal=10, total_amount=10)

    slow, fresh, done, paid = order("R-SLOW"), order("R-FRESH"), order("R-DONE"), order("R-PAID", "completed")
    db_session.add_all([slow, fresh, done, paid])
    await db_session.flush()
    old = datetime.utcnow() - timedelta(minutes=45)
    db_session.add_all([
        m.RestaurantKitchenTicket(tenant_id=tid, order_id=slow.id, station="kitchen", status="queued", created_at=old),
        m.RestaurantKitchenTicket(tenant_id=tid, order_id=fresh.id, station="bar", status="queued"),
        m.RestaurantKitchenTicket(tenant_id=tid, order_id=done.id, station="kitchen", status="ready", created_at=old),
        m.RestaurantKitchenTicket(tenant_id=tid, order_id=paid.id, station="kitchen", status="queued", created_at=old),
    ])
    await db_session.commit()

    bad = await ac.post(RULES, headers=admin, json={"name": "Slow kitchen", "trigger": "delayed_kitchen_tickets",
                                                    "recipient_roles": ["company_admin"], "params": {"minutes": 0}})
    assert bad.status_code == 422
    made = await ac.post(RULES, headers=admin, json={"name": "Slow kitchen", "trigger": "delayed_kitchen_tickets",
                                                     "recipient_roles": ["company_admin"], "params": {"minutes": 20}})
    assert made.status_code == 200, made.text
    rid = made.json()["data"]["id"]
    prev = await ac.post(f"{RULES}/{rid}/run?preview=true", headers=admin)
    data = prev.json()["data"]
    assert data["matched_count"] == 1 and "R-SLOW" in data["summary"]
    sent = await ac.post(f"{RULES}/{rid}/run", headers=admin)
    assert sent.json()["data"]["status"] == "notified"
    assert (await ac.post(f"{RULES}/{rid}/run", headers=admin)).json()["data"]["status"] == "unchanged"
