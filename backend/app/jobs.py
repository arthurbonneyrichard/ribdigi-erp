"""Multi-tenant scheduled job runners (used by Celery and admin triggers)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import ops_status
from app import models as m
from app.db import SessionLocal

logger = logging.getLogger(__name__)

ACTIVE_TENANT_STATUSES = frozenset({"trial", "active"})
SYSTEM_USER_ID = "system"

# Prefer one event loop per Celery worker process so the shared async SQLAlchemy
# engine is not rebound across asyncio.run() cycles (different-loop Futures).
_worker_loop: asyncio.AbstractEventLoop | None = None


def run_async(coro: Awaitable[Any]) -> Any:
    """Run an async coroutine from a sync Celery worker process."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        global _worker_loop
        if _worker_loop is None or _worker_loop.is_closed():
            _worker_loop = asyncio.new_event_loop()
            asyncio.set_event_loop(_worker_loop)
        return _worker_loop.run_until_complete(coro)
    # Nested running loop (unusual in Celery) — run on a fresh loop in a thread.
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


async def list_active_tenant_ids(db: AsyncSession) -> list[str]:
    rows = (
        await db.execute(
            select(m.Tenant.id).where(
                m.Tenant.status.in_(list(ACTIVE_TENANT_STATUSES)),
                m.Tenant.suspended_at.is_(None),
            )
        )
    ).scalars().all()
    return list(rows)


async def _for_each_tenant(
    work: Callable[[AsyncSession, str], Awaitable[dict | int | list]],
) -> dict[str, Any]:
    results: list[Any] = []
    async with SessionLocal() as db:
        tenant_ids = await list_active_tenant_ids(db)
        for tenant_id in tenant_ids:
            try:
                outcome = await work(db, tenant_id)
                await db.commit()
                results.append({"tenant_id": tenant_id, "ok": True, "result": outcome})
            except Exception as exc:  # noqa: BLE001 — isolate tenant failures in batch jobs
                logger.exception("Scheduled job failed for tenant %s", tenant_id)
                await db.rollback()
                results.append({"tenant_id": tenant_id, "ok": False, "error": "job_failed"})
    return {"tenants": len(results), "results": results}


async def job_scan_low_stock() -> dict:
    from app import notifications as notifications_svc

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        created = await notifications_svc.scan_low_stock(db, tenant_id)
        return {"created": created}

    return await _for_each_tenant(work)


async def job_scan_payment_due() -> dict:
    from app import notifications as notifications_svc

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        created = await notifications_svc.scan_payment_due(db, tenant_id)
        return {"created": created}

    return await _for_each_tenant(work)


async def job_scan_quotation_expiry() -> dict:
    from app import notifications as notifications_svc

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        created = await notifications_svc.scan_quotation_expiry(db, tenant_id)
        return {"created": created}

    return await _for_each_tenant(work)


async def job_scan_batch_expiry() -> dict:
    from app import notifications as notifications_svc

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        from app import fmcg_alerts
        from app.packages import canonicalize_industry

        tenant = await db.get(m.Tenant, tenant_id)
        if tenant is not None and canonicalize_industry(getattr(tenant, "industry", None)) == "fmcg":
            # FMCG companies have their own warning days and vehicle document alerts.
            sent = await fmcg_alerts.scan(db, tenant_id)
            from app import fmcg_tracking

            # Staff location points are kept 30 days, then deleted.
            await fmcg_tracking.purge_old(db, tenant_id)
            return {"created": sent["batch"] + sent["vehicle"], "fmcg": sent}
        created = await notifications_svc.scan_batch_expiry(db, tenant_id)
        return {"created": created}

    return await _for_each_tenant(work)


async def job_scan_recurring_expense_due() -> dict:
    from app import notifications as notifications_svc

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        created = await notifications_svc.scan_recurring_expense_due(db, tenant_id)
        return {"created": created}

    return await _for_each_tenant(work)


async def job_generate_recurring_expenses() -> dict:
    from app import expenses as expenses_svc

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        created = await expenses_svc.generate_due_recurring(
            db, tenant_id=tenant_id, user_id=SYSTEM_USER_ID
        )
        return {"created": len(created), "expense_ids": [e.id for e in created]}

    return await _for_each_tenant(work)


async def job_run_due_backups() -> dict:
    from app import backup as backup_svc

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        outcome = await backup_svc.run_scheduled_backup_if_due(
            db, tenant_id=tenant_id, user_id=SYSTEM_USER_ID
        )
        # The Celery result line truncates nested dicts, so say plainly what happened per company.
        reason = outcome.get("reason")
        if outcome.get("ran"):
            logger.info("Backup created for tenant %s: %s", tenant_id, outcome.get("filename"))
        elif reason in {"failed", "dir_not_writable"}:
            logger.error("Backup failed for tenant %s (%s): %s", tenant_id, reason, outcome.get("error"))
        else:
            logger.info("Backup skipped for tenant %s: %s", tenant_id, reason)
        return outcome

    return await _for_each_tenant(work)


async def job_scan_trial_lifecycle() -> dict:
    from app import tenants as tenants_svc

    async with SessionLocal() as db:
        try:
            outcome = await tenants_svc.process_trial_lifecycle(db)
            await db.commit()
            return {"ok": True, **outcome}
        except Exception as exc:  # noqa: BLE001
            logger.exception("Trial lifecycle job failed")
            await db.rollback()
            return {"ok": False, "error": "job_failed"}


async def job_run_due_report_emails() -> dict:
    from app import report_schedules as report_schedules_svc

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        return await report_schedules_svc.run_due_schedules_for_tenant(db, tenant_id)

    return await _for_each_tenant(work)


async def job_refresh_fx_rates() -> dict:
    from app import fx as fx_svc
    from app.config import settings

    if (settings.FX_PROVIDER or "").strip().lower() in {"disabled", "off", "none"}:
        return {"skipped": True, "reason": "FX_PROVIDER disabled"}

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        tenant = (
            await db.execute(select(m.Tenant).where(m.Tenant.id == tenant_id))
        ).scalar_one()
        if not bool(getattr(tenant, "fx_auto_refresh", True)):
            return {"skipped": True, "reason": "fx_auto_refresh=false"}
        return await fx_svc.refresh_tenant_rates(db, tenant_id=tenant_id, create_missing=False)

    return await _for_each_tenant(work)


async def job_sync_bank_feeds() -> dict:
    from app import bank_connectors as bank_connectors_svc
    from app.config import settings

    if not bool(settings.BANK_FEED_SYNC_ENABLED):
        return {"skipped": True, "reason": "BANK_FEED_SYNC_ENABLED=false"}

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        return await bank_connectors_svc.sync_tenant_auto_connections(
            db, tenant_id=tenant_id, user_id=SYSTEM_USER_ID
        )

    return await _for_each_tenant(work)


async def job_archive_cold_audit_logs() -> dict:
    from app import audit as audit_svc

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        return await audit_svc.archive_cold_logs(
            db, tenant_id=tenant_id, user_id=SYSTEM_USER_ID
        )

    return await _for_each_tenant(work)


async def job_retry_due_webhooks() -> dict:
    """Re-attempt pending_retry webhook deliveries that are due (BR-18.6)."""
    from app import webhooks as webhooks_svc

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        return await webhooks_svc.process_due_retries(db, tenant_id=tenant_id)

    return await _for_each_tenant(work)


async def job_scan_ai_security_alerts() -> dict:
    """Rule-based AI Security Monitor scan (BR-21.10)."""
    from app import ai_security as ai_security_svc

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        from app import entitlements

        if not await entitlements.allowed_for(db, tenant_id, "ai"):
            return {"created": 0, "updated": 0, "notified": 0, "enabled": False}
        summary = await ai_security_svc.scan_tenant(
            db, tenant_id=tenant_id, actor_user_id=SYSTEM_USER_ID, notify=True
        )
        return {
            "created": summary.get("created", 0),
            "updated": summary.get("updated", 0),
            "notified": summary.get("notified", 0),
            "enabled": summary.get("enabled", False),
        }

    return await _for_each_tenant(work)


async def job_send_weekly_ai_insight_digest() -> dict:
    """Email dashboard-rule insights to each active tenant's admins (BR-21.2)."""
    from app import ai_digest as ai_digest_svc

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        from app import entitlements

        if not await entitlements.allowed_for(db, tenant_id, "ai"):
            return {"skipped": True, "reason": "not_in_package"}
        return await ai_digest_svc.send_tenant_digest(
            db,
            tenant_id=tenant_id,
            actor_user_id=SYSTEM_USER_ID,
        )

    return await _for_each_tenant(work)


async def job_process_subscription_renewals() -> dict:
    from app import saas_billing as billing_svc

    async with SessionLocal() as db:
        try:
            outcome = await billing_svc.process_due_renewals(db)
            await db.commit()
            return {"ok": True, **outcome}
        except Exception:
            logger.exception("Subscription renewal job failed")
            await db.rollback()
            return {"ok": False, "error": "job_failed"}


async def job_expire_ecommerce_reservations() -> dict:
    from app import ecommerce as ecom

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        expired = await ecom.expire_due_reservations(db, tenant_id)
        return {"expired": expired}

    return await _for_each_tenant(work)


async def job_sync_ecommerce_connectors() -> dict:
    from app import ecommerce as ecom
    from app import ecommerce_connectors as connectors_svc
    from sqlalchemy import select

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        from app import entitlements

        if not await entitlements.allowed_for(db, tenant_id, "online_store"):
            return {"skipped": True, "reason": "not_in_package"}
        retried = await connectors_svc.retry_failed_syncs(db, tenant_id)
        tenant = await ecom.get_tenant(db, tenant_id)
        due = (
            await db.execute(
                select(m.EcommerceConnector).where(
                    m.EcommerceConnector.tenant_id == tenant_id,
                    m.EcommerceConnector.is_enabled.is_(True),
                    m.EcommerceConnector.platform == "woocommerce",
                )
            )
        ).scalars().all()
        ran = 0
        for connector in due:
            running = (
                await db.execute(
                    select(m.EcommerceSyncJob).where(
                        m.EcommerceSyncJob.tenant_id == tenant_id,
                        m.EcommerceSyncJob.connector_id == connector.id,
                        m.EcommerceSyncJob.status == "running",
                    )
                )
            ).scalar_one_or_none()
            if running is not None:
                continue
            await connectors_svc.run_connector_sync(
                db, tenant=tenant, connector=connector, kind="products"
            )
            ran += 1
        return {"retried": retried, "synced": ran}

    return await _for_each_tenant(work)


async def job_scan_hr_escalations() -> dict:
    from app import hrm_delegation

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        return {"created": await hrm_delegation.scan_escalations(db, tenant_id)}

    return await _for_each_tenant(work)


async def _for_each_hotel(work) -> dict:
    """Run `work(db, tenant_id)` for every active hotel, on the main database and each desk's own."""
    from app.db import on_desk
    from app.desks import desk_urls, separate_databases

    places = [None, *desk_urls()] if separate_databases() else [None]
    results: list[dict] = []
    for desk in places:
        with on_desk(desk):
            async with SessionLocal() as db:
                tenant_ids = (
                    await db.execute(
                        select(m.Tenant.id).where(
                            m.Tenant.status.in_(list(ACTIVE_TENANT_STATUSES)),
                            m.Tenant.suspended_at.is_(None),
                            m.Tenant.industry == "hotel",
                        )
                    )
                ).scalars().all()
                for tenant_id in tenant_ids:
                    try:
                        outcome = await work(db, tenant_id)
                        await db.commit()
                        results.append({"tenant_id": tenant_id, "ok": True, "result": outcome})
                    except Exception:  # noqa: BLE001 — one hotel failing must not stop the rest
                        logger.exception("Hotel job failed for tenant %s", tenant_id)
                        await db.rollback()
                        results.append({"tenant_id": tenant_id, "ok": False, "error": "job_failed"})
    return {"tenants": len(results), "results": results}


async def job_sync_hotel_channels() -> dict:
    """Read each linked booking site's calendar (iCal) so its bookings close the room here."""
    from app import hotel_channels

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        return await hotel_channels.sync_all(db, tenant_id=tenant_id)

    return await _for_each_hotel(work)


async def job_hotel_daily_close() -> dict:
    """Each morning: earn last night's room revenue on every open hotel bill, and free expired online holds."""
    from app import hotel as hotel_svc

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        return {
            "room_revenue": await hotel_svc.recognise_open_stays(db, tenant_id=tenant_id),
            "online_holds_expired": await hotel_svc.expire_online_holds(db, tenant_id=tenant_id),
        }

    return await _for_each_hotel(work)


async def job_send_gym_renewal_reminders() -> dict:
    """Each morning: remind members whose plan ends within 7 days, for gyms that switched this on.

    Off by default. Once per channel per day, so a second run does nothing.
    """
    from fastapi import HTTPException

    from app import gym_crm
    from app.db import on_desk
    from app.desks import desk_urls, separate_databases

    places = [None, *desk_urls()] if separate_databases() else [None]
    results: list[dict] = []
    for desk in places:
        with on_desk(desk):
            async with SessionLocal() as db:
                tenant_ids = (
                    await db.execute(
                        select(m.Tenant.id).where(
                            m.Tenant.status.in_(list(ACTIVE_TENANT_STATUSES)), m.Tenant.suspended_at.is_(None), m.Tenant.industry == "gym"
                        )
                    )
                ).scalars().all()
                for tenant_id in tenant_ids:
                    setting = await gym_crm.reminder_setting(db, tenant_id)
                    channels = {"sms": ["sms"], "email": ["email"], "both": ["sms", "email"]}.get(setting, [])
                    for channel in channels:
                        try:
                            camp = await gym_crm.run_renewal_reminders(db, tenant_id, channel=channel, user_id=None)
                            await db.commit()
                            results.append({"tenant_id": tenant_id, "channel": channel, "ok": True, "counts": camp.get("counts")})
                        except HTTPException as exc:  # already sent today: nothing to do
                            await db.rollback()
                            results.append({"tenant_id": tenant_id, "channel": channel, "ok": True, "skipped": str(exc.detail)})
                        except Exception:  # noqa: BLE001 - one gym failing must not stop the rest
                            logger.exception("Gym reminder job failed for tenant %s", tenant_id)
                            await db.rollback()
                            results.append({"tenant_id": tenant_id, "channel": channel, "ok": False, "error": "job_failed"})
    return {"gyms": len({r["tenant_id"] for r in results}), "results": results}


async def job_sample_server_health() -> dict:
    """One server reading a minute for the owner's monitor (history + alerts)."""
    from app import server_monitor

    async with SessionLocal() as db:
        try:
            snap = await server_monitor.record(db, source="worker")
            return {"ok": True, "status": snap.get("status")}
        except Exception:  # noqa: BLE001
            logger.exception("Server health sample failed")
            await db.rollback()
            return {"ok": False, "error": "job_failed"}


async def job_deliver_security_alerts() -> dict:
    """Send queued security alerts (retries failed ones with backoff)."""
    from app import security_events

    async with SessionLocal() as db:
        try:
            return {"ok": True, **await security_events.deliver_pending(db)}
        except Exception:  # noqa: BLE001
            logger.exception("Security alert delivery failed")
            await db.rollback()
            return {"ok": False, "error": "job_failed"}


async def job_security_daily_summary() -> dict:
    """Queue the owner's daily security summary."""
    from app import security_events

    async with SessionLocal() as db:
        try:
            alert = await security_events.daily_summary(db)
            await db.commit()
            return {"ok": True, "queued": alert is not None}
        except Exception:  # noqa: BLE001
            logger.exception("Security daily summary failed")
            await db.rollback()
            return {"ok": False, "error": "job_failed"}


async def job_run_automation_rules() -> dict:
    """Evaluate every company's active automation rules (duplicate-protected by cooldown)."""
    from app import automation as automation_svc

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        return await automation_svc.run_due_rules(db, tenant_id)

    return await _for_each_tenant(work)


async def job_scan_field_marketing() -> dict:
    """Field team reminders, missed visits, forgotten check-outs and location retention."""
    from app import field_jobs

    async with SessionLocal() as db:
        try:
            outcome = await field_jobs.scan(db)
            await db.commit()
            return {"ok": True, **outcome}
        except Exception:  # noqa: BLE001
            logger.exception("Field marketing scan failed")
            await db.rollback()
            return {"ok": False, "error": "job_failed"}


async def job_house_crm_sweep() -> dict:
    """WhatsApp retries and files, overdue tickets, due campaigns and automation rules."""
    from app import house_crm_automation, house_crm_campaigns, house_crm_erp, house_crm_inbox, house_crm_tickets

    async with SessionLocal() as db:
        try:
            events = await house_crm_inbox.retry_events(db)
            media = await house_crm_inbox.keep_pending_media(db)
            overdue = await house_crm_tickets.alert_overdue(db)
            await db.commit()
        except Exception:  # noqa: BLE001
            logger.exception("House CRM sweep failed")
            await db.rollback()
            return {"ok": False, "error": "job_failed"}
    result: dict = {"ok": True, "events": events, "media": media, "overdue": overdue}
    # Each in its own session, so a failure in one does not hold back the other.
    steps = (("campaign_sent", house_crm_campaigns.run_due), ("automation_runs", house_crm_automation.run_due), ("access_expired", house_crm_erp.close_expired))
    for key, step in steps:
        async with SessionLocal() as db:
            try:
                result[key] = await step(db)
            except Exception:  # noqa: BLE001
                logger.exception("House CRM sweep step %s failed", key)
                await db.rollback()
                result.update(ok=False, error="job_failed")
    return result


async def job_run_integrity_checks() -> dict:
    """Check each company's books and stock, report errors, tidy old retry keys. Never repairs."""
    from app import integrity as integrity_svc

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        return await integrity_svc.nightly(db, tenant_id)

    return await _for_each_tenant(work)


async def job_scan_activity_controls() -> dict:
    """Raise review alerts for each company. Never acts against anyone."""
    from app import controls as controls_svc

    async def work(db: AsyncSession, tenant_id: str) -> dict:
        return await controls_svc.nightly(db, tenant_id)

    return await _for_each_tenant(work)


JOB_HANDLERS: dict[str, Callable[[], Awaitable[dict]]] = {
    "house_crm_sweep": job_house_crm_sweep,
    "scan_field_marketing": job_scan_field_marketing,
    "scan_activity_controls": job_scan_activity_controls,
    "run_integrity_checks": job_run_integrity_checks,
    "run_automation_rules": job_run_automation_rules,
    "sample_server_health": job_sample_server_health,
    "deliver_security_alerts": job_deliver_security_alerts,
    "security_daily_summary": job_security_daily_summary,
    "scan_low_stock": job_scan_low_stock,
    "scan_payment_due": job_scan_payment_due,
    "scan_quotation_expiry": job_scan_quotation_expiry,
    "scan_batch_expiry": job_scan_batch_expiry,
    "scan_recurring_expense_due": job_scan_recurring_expense_due,
    "generate_recurring_expenses": job_generate_recurring_expenses,
    "run_due_backups": job_run_due_backups,
    "scan_trial_lifecycle": job_scan_trial_lifecycle,
    "run_due_report_emails": job_run_due_report_emails,
    "refresh_fx_rates": job_refresh_fx_rates,
    "sync_bank_feeds": job_sync_bank_feeds,
    "archive_cold_audit_logs": job_archive_cold_audit_logs,
    "retry_due_webhooks": job_retry_due_webhooks,
    "scan_ai_security_alerts": job_scan_ai_security_alerts,
    "send_weekly_ai_insight_digest": job_send_weekly_ai_insight_digest,
    "process_subscription_renewals": job_process_subscription_renewals,
    "expire_ecommerce_reservations": job_expire_ecommerce_reservations,
    "sync_ecommerce_connectors": job_sync_ecommerce_connectors,
    "scan_hr_escalations": job_scan_hr_escalations,
    "hotel_daily_close": job_hotel_daily_close,
    "sync_hotel_channels": job_sync_hotel_channels,
    "send_gym_renewal_reminders": job_send_gym_renewal_reminders,
}


# Every scheduled and manual run records whether it worked. The Celery tasks look these functions up by
# name when they run, so replacing the module attribute covers them too.
for _name, _job in list(JOB_HANDLERS.items()):
    JOB_HANDLERS[_name] = ops_status.tracked(_name, _job)
    globals()[_job.__name__] = JOB_HANDLERS[_name]


async def run_job(name: str) -> dict:
    handler = JOB_HANDLERS.get(name)
    if not handler:
        raise ValueError(f"Unknown job: {name}")
    outcome = await handler()
    return {"job": name, **outcome}
