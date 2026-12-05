"""Shared rules for Ribdigi House field marketing: settings, time, location, text and notices.

Everything here belongs to the software owner's workspace. Times are stored as naive UTC; "a day"
is the day in the field team's own timezone.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import audit as audit_svc
from app import models as m
from app import notifications as notifications_svc
from app.rbac import FIELD_MARKETER_ROLE, FIELD_MARKETING_ADMIN_ROLES

MODULE = "field_marketing"
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

STATUSES = (
    "new",
    "contacted",
    "interested",
    "follow_up",
    "demo_scheduled",
    "proposal_sent",
    "negotiation",
    "converted",
    "not_interested",
    "lost",
)
# A lead that has shown real interest. Counted once, the first time it gets here.
QUALIFIED = frozenset({"interested", "follow_up", "demo_scheduled", "proposal_sent", "negotiation", "converted"})
INTERESTED = QUALIFIED - {"converted"}
CLOSED = frozenset({"converted", "not_interested", "lost"})
IMPORTANT_STATUSES = frozenset({"demo_scheduled", "proposal_sent", "negotiation", "lost"})
# Only a recorded, paying customer is "converted": the software owner does that (field_leads.convert).
MARKETER_STATUSES = tuple(s for s in STATUSES if s != "converted")
# Flags that mean a visit's location cannot support the claim that someone was there.
DOUBT_FLAGS = frozenset({"no_location", "far_from_business", "impossible_travel", "suspect_accuracy"})

NOTICE_VERSION = 1


def notice_text(settings: m.MktSettings) -> str:
    days = ", ".join(d.capitalize() for d in settings.work_days)
    return (
        "Ribdigi House records where you are when you press Check in or Check out, for work and for each "
        "business visit. If you also switch on live sharing, your phone's position is sent while you are "
        f"checked in for work, only between {settings.work_start} and {settings.work_end} ({days}) and only "
        "while this app is open on your screen. Nothing is collected when you are off duty. You can switch "
        "live sharing off at any time. Only the software owner and platform admins can see your location. "
        f"Shared positions are deleted after {settings.ping_retention_days} days, and the positions saved "
        f"with check-ins and visits after {settings.location_retention_days} days. A phone's position is a "
        "useful record, not proof on its own."
    )


def utcnow() -> datetime:
    return datetime.utcnow()


def iso(value: datetime | None) -> str | None:
    return value.replace(microsecond=0).isoformat() + "Z" if value else None


async def get_settings(db: AsyncSession, tenant_id: str) -> m.MktSettings:
    row = (await db.execute(select(m.MktSettings).where(m.MktSettings.tenant_id == tenant_id))).scalar_one_or_none()
    if row is None:
        row = m.MktSettings(
            tenant_id=tenant_id,
            timezone="Africa/Accra",
            work_start="07:30",
            work_end="18:30",
            work_days=["mon", "tue", "wed", "thu", "fri", "sat"],
            tracking_enabled=True,
            far_distance_m=200,
            rough_accuracy_m=100,
            short_visit_minutes=3,
            ping_retention_days=30,
            location_retention_days=365,
            report_required_before_check_in=True,
            updated_at=utcnow(),
        )
        db.add(row)
        await db.flush()
    return row


def serialize_settings(row: m.MktSettings) -> dict:
    return {
        key: getattr(row, key)
        for key in (
            "timezone",
            "work_start",
            "work_end",
            "work_days",
            "tracking_enabled",
            "far_distance_m",
            "rough_accuracy_m",
            "short_visit_minutes",
            "ping_retention_days",
            "location_retention_days",
            "report_required_before_check_in",
        )
    }


def zone(settings: m.MktSettings) -> ZoneInfo:
    try:
        return ZoneInfo(settings.timezone or "Africa/Accra")
    except Exception:  # noqa: BLE001 - a bad stored zone must not stop the field team
        return ZoneInfo("UTC")


def local(settings: m.MktSettings, at: datetime) -> datetime:
    return at.replace(tzinfo=timezone.utc).astimezone(zone(settings))


def local_day(settings: m.MktSettings, at: datetime | None = None) -> date:
    return local(settings, at or utcnow()).date()


def day_bounds(settings: m.MktSettings, day: date, last: date | None = None) -> tuple[datetime, datetime]:
    """[start, end) in naive UTC for a local day, or a run of days up to `last`."""
    tz = zone(settings)
    start = datetime.combine(day, time(0, 0), tzinfo=tz)
    end = datetime.combine((last or day) + timedelta(days=1), time(0, 0), tzinfo=tz)
    return (
        start.astimezone(timezone.utc).replace(tzinfo=None),
        end.astimezone(timezone.utc).replace(tzinfo=None),
    )


def _clock(value: str) -> time:
    return time(int(value[:2]), int(value[3:5]))


def within_hours(settings: m.MktSettings, at: datetime) -> bool:
    here = local(settings, at)
    if WEEKDAYS[here.weekday()] not in (settings.work_days or []):
        return False
    return _clock(settings.work_start) <= here.time() <= _clock(settings.work_end)


def to_utc(settings: m.MktSettings, value: datetime) -> datetime:
    """A time from the browser: with an offset it is used as sent; without one it is local time."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=zone(settings))
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def num(value) -> float | None:
    return float(value) if value is not None else None


def coords(lat, lon, accuracy=None) -> dict | None:
    if lat is None or lon is None:
        return None
    return {"latitude": float(lat), "longitude": float(lon), "accuracy_m": num(accuracy)}


# --- text -------------------------------------------------------------------------------


def clean(value: str | None, label: str, max_length: int = 2000, *, required: bool = False) -> str | None:
    """Free text typed by field staff. Links and emails are allowed; empty punctuation is not."""
    out = (value or "").strip()
    if not out:
        if required:
            raise HTTPException(status_code=422, detail=f"{label} is required")
        return None
    if len(out) > max_length:
        raise HTTPException(status_code=422, detail=f"{label} is too long")
    if not re.search(r"[^\W_]", out):
        raise HTTPException(status_code=422, detail=f"{label} needs words or numbers")
    return out


def normalize_phone(value: str | None, label: str = "Phone number") -> str | None:
    """E.164. A local Ghana number typed as 024 123 4567 becomes +233241234567."""
    raw = re.sub(r"[\s\-().]", "", (value or "").strip())
    if not raw:
        return None
    if raw.startswith("00"):
        raw = "+" + raw[2:]
    elif raw.startswith("0") and len(raw) == 10:
        raw = "+233" + raw[1:]
    elif raw.startswith("233") and len(raw) == 12:
        raw = "+" + raw
    if not re.fullmatch(r"\+[1-9]\d{7,14}", raw):
        raise HTTPException(status_code=422, detail=f"{label} is not a valid phone number")
    return raw


_NAME_NOISE = {"ltd", "limited", "enterprise", "enterprises", "ent", "company", "co", "the", "gh", "ghana", "and"}


def name_key(value: str) -> str:
    words = re.findall(r"[^\W_]+", (value or "").casefold())
    kept = [w for w in words if w not in _NAME_NOISE]
    return " ".join(kept or words)[:180]


def place_key(value: str | None) -> str:
    return " ".join(re.findall(r"[^\W_]+", (value or "").casefold()))


async def lock(db: AsyncSession, key: str) -> None:
    """One writer at a time for checks that a unique index cannot express (Postgres only)."""
    if db.get_bind().dialect.name == "postgresql":
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": key})


# --- people -----------------------------------------------------------------------------


async def user_names(db: AsyncSession, tenant_id: str, ids) -> dict[str, str]:
    wanted = sorted({i for i in ids if i})
    if not wanted:
        return {}
    rows = (
        await db.execute(
            select(m.User.id, m.User.full_name).where(m.User.tenant_id == tenant_id, m.User.id.in_(wanted))
        )
    ).all()
    found = {row[0]: row[1] for row in rows}
    return {i: found.get(i, "Removed staff") for i in wanted}


async def marketer_rows(db: AsyncSession, tenant_id: str, *, active_only: bool = False) -> list[tuple[m.MktMarketer, m.User]]:
    stmt = (
        select(m.MktMarketer, m.User)
        .join(m.User, m.User.id == m.MktMarketer.user_id)
        .where(m.MktMarketer.tenant_id == tenant_id, m.User.tenant_id == tenant_id, m.User.role == FIELD_MARKETER_ROLE)
        .order_by(m.User.full_name)
    )
    if active_only:
        stmt = stmt.where(m.User.is_active.is_(True))
    return [(row[0], row[1]) for row in (await db.execute(stmt)).all()]


async def require_marketer(db: AsyncSession, tenant_id: str, user_id: str, *, active: bool = False) -> tuple[m.MktMarketer, m.User]:
    row = (
        await db.execute(
            select(m.MktMarketer, m.User)
            .join(m.User, m.User.id == m.MktMarketer.user_id)
            .where(
                m.MktMarketer.tenant_id == tenant_id,
                m.MktMarketer.user_id == user_id,
                m.User.tenant_id == tenant_id,
                m.User.role == FIELD_MARKETER_ROLE,
            )
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Field marketer not found")
    if active and not row[1].is_active:
        raise HTTPException(status_code=409, detail="That field marketer is not active")
    return row[0], row[1]


async def audit(db: AsyncSession, tenant_id: str, user_id: str | None, action: str, entity: str, entity_id: str | None, details: dict | None = None) -> None:
    await audit_svc.record_event(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        module=MODULE,
        action=action,
        entity=entity,
        entity_id=entity_id,
        details=details or {},
    )


async def notify_user(db: AsyncSession, tenant_id: str, user_id: str, title: str, message: str, *, entity_type: str | None = None, entity_id: str | None = None) -> None:
    await notifications_svc.create_notification(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        category=MODULE,
        title=title[:200],
        message=message[:1000],
        entity_type=entity_type,
        entity_id=entity_id,
    )


async def admin_ids(db: AsyncSession, tenant_id: str) -> list[str]:
    return list(
        (
            await db.execute(
                select(m.User.id).where(
                    m.User.tenant_id == tenant_id,
                    m.User.is_active.is_(True),
                    m.User.role.in_(sorted(FIELD_MARKETING_ADMIN_ROLES)),
                )
            )
        ).scalars()
    )


async def notify_admins(db: AsyncSession, tenant_id: str, title: str, message: str, *, entity_type: str | None = None, entity_id: str | None = None) -> None:
    """One note per administrator, so support and finance never see field information."""
    for user_id in await admin_ids(db, tenant_id):
        await notify_user(db, tenant_id, user_id, title, message, entity_type=entity_type, entity_id=entity_id)
