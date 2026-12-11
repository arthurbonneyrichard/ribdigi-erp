"""Background job outcomes and failing outside connections, for the platform health page.

Only names, times and counts are kept: no company ids, addresses, tokens, payloads or error text.
Job outcomes live in Redis (shared by the worker and the API) with an in-process fallback.
"""

from __future__ import annotations

import functools
import json
import logging
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as m

logger = logging.getLogger(__name__)

JOBS_KEY = "ribdigi:monitor:jobs"
# A job that fails this many runs in a row raises an alert.
REPEATED = 3
_mem: dict[str, dict] = {}


def reset_for_tests() -> None:
    _mem.clear()


def _now() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def failures_in(outcome: Any) -> tuple[bool, int]:
    """(did anything fail, how many companies) from what a job returned."""
    if not isinstance(outcome, dict):
        return False, 0
    results = outcome.get("results")
    companies = 0
    if isinstance(results, list):
        companies = len({
            r.get("tenant_id") or index
            for index, r in enumerate(results)
            if isinstance(r, dict) and r.get("ok") is False
        })
    return companies > 0 or outcome.get("ok") is False, companies


async def _read_all() -> dict[str, dict]:
    from app import server_monitor

    client = await server_monitor._redis()
    if client is None:
        return dict(_mem)
    try:
        return {name: json.loads(raw) for name, raw in (await client.hgetall(JOBS_KEY)).items()}
    except Exception:
        return dict(_mem)
    finally:
        await server_monitor._close(client)


async def record_job(name: str, *, failed: bool, companies: int = 0) -> None:
    """Never lets bookkeeping break the job it is recording."""
    from app import server_monitor

    try:
        row = (await _read_all()).get(name) or {}
        row["last_run_at"] = _now()
        row["failed_companies"] = companies
        if failed:
            row["last_failure_at"] = row["last_run_at"]
            row["failures_in_a_row"] = int(row.get("failures_in_a_row") or 0) + 1
        else:
            row["failures_in_a_row"] = 0
        _mem[name] = row
        client = await server_monitor._redis()
        if client is not None:
            try:
                await client.hset(JOBS_KEY, name, json.dumps(row))
            finally:
                await server_monitor._close(client)
    except Exception:
        logger.exception("Could not record the outcome of job %s", name)


def tracked(name: str, job: Callable[[], Awaitable[dict]]) -> Callable[[], Awaitable[dict]]:
    @functools.wraps(job)
    async def run() -> dict:
        try:
            outcome = await job()
        except Exception:
            await record_job(name, failed=True)
            raise
        failed, companies = failures_in(outcome)
        await record_job(name, failed=failed, companies=companies)
        return outcome

    run.__tracked_job__ = name  # type: ignore[attr-defined]
    return run


async def job_report() -> list[dict]:
    rows = [{"name": name, **row} for name, row in (await _read_all()).items()]
    return sorted(rows, key=lambda r: (-int(r.get("failures_in_a_row") or 0), r["name"]))


def _connection_queries() -> list[tuple[str, str, Any, list]]:
    since = datetime.utcnow() - timedelta(hours=24)
    return [
        ("webhooks", "Webhook deliveries not getting through (24 h)", m.WebhookDelivery,
         [m.WebhookDelivery.status.in_(("failed", "pending_retry")), m.WebhookDelivery.created_at >= since]),
        ("bank_feeds", "Bank feeds whose last sync failed", m.BankAccountConnection,
         [m.BankAccountConnection.is_active.is_(True), m.BankAccountConnection.last_sync_status == "error"]),
        ("online_shop", "Online shop connectors with an error", m.EcommerceConnector,
         [m.EcommerceConnector.is_enabled.is_(True), m.EcommerceConnector.last_error.is_not(None)]),
        ("booking_calendars", "Booking calendars whose last sync failed", m.HotelChannelFeed,
         [m.HotelChannelFeed.is_active.is_(True), m.HotelChannelFeed.last_status.like("Failed%")]),
    ]


async def _count(db: AsyncSession, totals: dict[str, dict]) -> None:
    for key, _label, model, where in _connection_queries():
        count, companies = (
            await db.execute(select(func.count(), func.count(distinct(model.tenant_id))).where(*where))
        ).one()
        totals[key]["count"] += int(count or 0)
        totals[key]["companies"] += int(companies or 0)


async def connection_report(db: AsyncSession) -> dict:
    """Counts across the main database and every desk database."""
    from app.config import settings
    from app.db import engine_for
    from app.desks import desk_urls

    totals = {key: {"key": key, "label": label, "count": 0, "companies": 0}
              for key, label, _model, _where in _connection_queries()}
    unread: list[str] = []
    try:
        await _count(db, totals)
    except Exception:
        logger.exception("Could not count failing connections")
        await db.rollback()
        unread.append("main")
    seen = {settings.DATABASE_URL, ""}
    for desk, url in sorted(desk_urls().items()):
        if url in seen:
            continue
        seen.add(url)
        try:
            async with AsyncSession(engine_for(desk)) as other:
                await _count(other, totals)
        except Exception:
            logger.exception("Could not count failing connections for the %s desk", desk)
            unread.append(desk)
    return {"items": list(totals.values()), "unread": unread}


def checks(jobs: list[dict] | None, connections: dict | None) -> list[tuple[str, str, str, str, str]]:
    """(key, label, status, value, detail) rows for the health checks list."""
    out = []
    if jobs:
        failing = [j for j in jobs if int(j.get("failures_in_a_row") or 0) > 0]
        repeated = [j for j in failing if j["failures_in_a_row"] >= REPEATED]
        status = "critical" if repeated else ("warn" if failing else "ok")
        value = f"{len(failing)} failing" if failing else "all passed"
        detail = ", ".join(j["name"] for j in (repeated or failing)[:4]) or f"{len(jobs)} jobs seen"
        out.append(("jobs", "Background job results", status, value, detail))
    if connections:
        broken = [i for i in connections["items"] if i["count"]]
        status = "warn" if broken or connections["unread"] else "ok"
        value = f"{sum(i['count'] for i in broken)} failing" if broken else "no failures"
        detail = "; ".join(f"{i['label']}: {i['count']}" for i in broken)
        if connections["unread"]:
            detail = f"{detail}; not read: {', '.join(connections['unread'])}".lstrip("; ")
        out.append(("connections", "Outside connections", status, value, detail))
    return out
