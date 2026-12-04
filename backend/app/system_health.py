"""What one company's administrator may know about the health of the ERP.

Shared services are reported only as working or not, with no host names, counts or sizes: those
belong to Ribdigi House's server monitor. Where nothing can prove a state, it is "unknown".
"""

from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import health as health_svc
from app import models as m
from app import server_monitor
from app.config import settings

OPERATIONAL = "operational"
DEGRADED = "degraded"
UNAVAILABLE = "unavailable"
UNKNOWN = "unknown"

CHECK_TIMEOUT_SECONDS = 4.0
CACHE_SECONDS = 30.0
AGENT_QUIET_AFTER = timedelta(minutes=5)

_cache: tuple[float, list[dict]] | None = None


def _item(key: str, label: str, status: str, detail: str) -> dict:
    return {"key": key, "label": label, "status": status, "detail": detail}


async def _bounded(check):
    try:
        return await asyncio.wait_for(check, CHECK_TIMEOUT_SECONDS)
    except Exception:  # noqa: BLE001 - a check that cannot finish tells us nothing
        return None


def _from_check(key: str, label: str, result: dict | None, down: str) -> dict:
    state = (result or {}).get("status")
    if state == "ok":
        return _item(key, label, OPERATIONAL, "Answering.")
    if state in ("error", "degraded"):
        return _item(key, label, UNAVAILABLE, down)
    return _item(key, label, UNKNOWN, "Not checked on this server.")


def _storage_state() -> dict:
    root = (settings.MEDIA_DIR or "").strip()
    if not root or not os.path.isdir(root):
        return _item("storage", "File storage", UNKNOWN, "No uploaded files folder has been used yet.")
    if not os.access(root, os.W_OK):
        return _item("storage", "File storage", UNAVAILABLE, "Files cannot be saved at the moment. Uploads may fail.")
    return _item("storage", "File storage", OPERATIONAL, "Files can be saved.")


async def _shared_services() -> list[dict]:
    """The same answer for every company, so it is worked out at most twice a minute."""
    global _cache
    if _cache and time.monotonic() - _cache[0] < CACHE_SECONDS:
        return _cache[1]
    redis = await _bounded(health_svc.check_redis())
    broker = await _bounded(asyncio.to_thread(lambda: asyncio.run(health_svc.check_celery_broker())))
    worker = await _bounded(server_monitor._worker_stats())
    items = [
        _from_check("redis", "Fast storage (Redis)", redis, "Sign-in limits and some live features may be affected."),
        _from_check("queue", "Job queue (RabbitMQ)", broker, "Emails, scheduled backups and alerts may be delayed."),
        _from_check("worker", "Background jobs (Celery)", worker, "Emails, scheduled backups and alerts may be delayed."),
    ]
    if items[2]["status"] == OPERATIONAL and (worker or {}).get("scheduled_jobs_stale"):
        items[2] = _item("worker", "Background jobs (Celery)", DEGRADED, "Scheduled jobs have not run recently.")
    items.append(_storage_state())
    _cache = (time.monotonic(), items)
    return items


def forget_cached() -> None:
    global _cache
    _cache = None


async def _database(db: AsyncSession) -> dict:
    # Reaching this function already needed the database to sign the request in.
    result = await _bounded(db.execute(text("SELECT 1")))
    if result is None:
        return _item("database", "Database", UNAVAILABLE, "Records cannot be read or saved reliably.")
    return _item("database", "Database", OPERATIONAL, "Answering.")


def _day(value: datetime) -> str:
    return value.strftime("%d %b %Y %H:%M UTC")


async def _backup(db: AsyncSession, tenant_id: str) -> dict:
    label = "Your company backup"
    rules = (
        await db.execute(select(m.BackupSettings).where(m.BackupSettings.tenant_id == tenant_id))
    ).scalar_one_or_none()
    latest = (
        await db.execute(
            select(m.BackupJob).where(m.BackupJob.tenant_id == tenant_id).order_by(m.BackupJob.created_at.desc()).limit(1)
        )
    ).scalar_one_or_none()
    good = (
        await db.execute(
            select(func.max(m.BackupJob.created_at)).where(
                m.BackupJob.tenant_id == tenant_id, m.BackupJob.status == "completed"
            )
        )
    ).scalar_one_or_none()
    last_good = f" Last good backup: {_day(good)}." if good else " No backup has completed yet."
    if latest is not None and latest.status == "failed":
        return _item("backup", label, UNAVAILABLE, "The last backup failed. Open Backup and run one." + last_good)
    if rules is not None and not rules.enabled:
        return _item("backup", label, DEGRADED, "Automatic backups are turned off." + last_good)
    if good is None:
        return _item("backup", label, UNKNOWN, "No backup has completed yet.")
    allowed = timedelta(days=9) if rules is not None and rules.frequency == "weekly" else timedelta(hours=48)
    if datetime.utcnow() - good > allowed:
        return _item("backup", label, DEGRADED, "A scheduled backup is overdue." + last_good)
    return _item("backup", label, OPERATIONAL, last_good.strip())


async def _printers(db: AsyncSession, tenant_id: str) -> list[dict]:
    printers = list(
        (
            await db.execute(
                select(m.Printer)
                .where(m.Printer.tenant_id == tenant_id, m.Printer.is_enabled.is_(True))
                .order_by(m.Printer.name)
                .limit(40)
            )
        ).scalars()
    )
    if not printers:
        return [_item("printers", "Printers", UNKNOWN, "No printer is set up. Printing through the computer's own print window cannot be checked.")]
    out = []
    for printer in printers:
        label = f"Printer: {printer.name}"
        key = f"printer:{printer.id}"
        if printer.connection_type == "browser_dialog":
            out.append(_item(key, label, UNKNOWN, "Uses the computer's print window, which the ERP cannot check."))
            continue
        if printer.connection_type == "print_agent":
            agent = await db.get(m.PrintAgent, printer.agent_id) if printer.agent_id else None
            if agent is None or agent.tenant_id != tenant_id or not agent.is_active:
                out.append(_item(key, label, UNAVAILABLE, "No till agent is connected to this printer."))
                continue
            if not agent.last_seen_at or datetime.utcnow() - agent.last_seen_at > AGENT_QUIET_AFTER:
                out.append(_item(key, label, UNAVAILABLE, "Its till agent is not checking in. Check that the computer and agent are on."))
                continue
        job = (
            await db.execute(
                select(m.PrintJob)
                .where(m.PrintJob.tenant_id == tenant_id, m.PrintJob.printer_id == printer.id, m.PrintJob.status.in_(("printed", "failed")))
                .order_by(m.PrintJob.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if job is None:
            out.append(_item(key, label, UNKNOWN, "Nothing has been printed yet, so it cannot be confirmed."))
        elif job.status == "failed":
            out.append(_item(key, label, DEGRADED, f"The last print failed ({_day(job.created_at)}). Check power, paper and cable."))
        else:
            out.append(_item(key, label, OPERATIONAL, f"The last print reached the printer ({_day(job.created_at)})."))
    return out


async def _tills(db: AsyncSession, tenant_id: str) -> list[dict]:
    recent = datetime.utcnow() - timedelta(days=7)
    devices = list(
        (
            await db.execute(
                select(m.PosDevice).where(m.PosDevice.tenant_id == tenant_id, m.PosDevice.last_seen_at >= recent).limit(500)
            )
        ).scalars()
    )
    if not devices:
        till = _item("tills", "Tills and offline selling", UNKNOWN, "No till has checked in during the last 7 days.")
    else:
        waiting = sum(d.pending_queue_count or 0 for d in devices)
        offline = sum(1 for d in devices if not d.selling_online)
        if waiting or offline:
            till = _item("tills", "Tills and offline selling", DEGRADED, f"{offline} till(s) last reported offline; {waiting} sale(s) were waiting to sync.")
        else:
            till = _item("tills", "Tills and offline selling", OPERATIONAL, f"{len(devices)} till(s) checked in this week with nothing waiting.")
    conflicts = (
        await db.execute(
            select(func.count())
            .select_from(m.OfflineSyncEvent)
            .where(
                m.OfflineSyncEvent.tenant_id == tenant_id,
                m.OfflineSyncEvent.conflict_code.is_not(None),
                m.OfflineSyncEvent.resolved_at.is_(None),
                m.OfflineSyncEvent.created_at >= recent,
            )
        )
    ).scalar_one()
    sync = (
        _item("sync", "Offline sales sync", DEGRADED, f"{conflicts} offline sync problem(s) from this week still need a decision.")
        if conflicts
        else _item("sync", "Offline sales sync", OPERATIONAL, "No unresolved sync problems from this week.")
    )
    return [till, sync]


async def company_health(db: AsyncSession, tenant_id: str) -> dict:
    services = [_item("api", "ERP server", OPERATIONAL, "It answered this page."), await _database(db)]
    services += await _shared_services()
    company = [await _backup(db, tenant_id), *await _tills(db, tenant_id), *await _printers(db, tenant_id)]
    return {"checked_at": datetime.utcnow().isoformat() + "Z", "services": services, "company": company}
