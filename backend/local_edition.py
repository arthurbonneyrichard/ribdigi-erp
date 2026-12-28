"""Local (own-machine) edition of the Ribdigi backend, started by Ribdigi ERP Desktop.

One company, one SQLite file, no Redis, no Celery, no cloud. Never run by the cloud deployment.
Everything it needs arrives as environment variables from the desktop shell:

  RIBDIGI_LOCAL_DATA        folder for the database and keys (the app's own data folder)
  RIBDIGI_LOCAL_PORT        port on 127.0.0.1
  RIBDIGI_LOCAL_ORIGIN      origin of the bundled web app (for CORS)
  RIBDIGI_LOCAL_COMPANY     company name  \\ used once, when the database is empty
  RIBDIGI_LOCAL_SLUG        company code  /
  RIBDIGI_LOCAL_INDUSTRY    industry (default retail)
  RIBDIGI_LOCAL_ADMIN_EMAIL, RIBDIGI_LOCAL_ADMIN_PASSWORD   first administrator, used once

The administrator password is read from the environment and never written to disk.
"""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import shutil
import sys
from datetime import datetime
from pathlib import Path


def _data_dir() -> Path:
    raw = os.environ.get("RIBDIGI_LOCAL_DATA", "").strip()
    if not raw:
        raise SystemExit("RIBDIGI_LOCAL_DATA is not set")
    path = Path(raw)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _keys(data: Path) -> dict[str, str]:
    """Per-install secrets, made on first start and kept in the user's own data folder."""
    file = data / "local-keys.json"
    if file.exists():
        return json.loads(file.read_text(encoding="utf-8"))
    keys = {
        "JWT_SECRET_KEY": secrets.token_urlsafe(48),
        "SECRETS_ENCRYPTION_KEY": secrets.token_urlsafe(32),
        "TOTP_ENCRYPTION_KEY": secrets.token_urlsafe(32),
        "BACKUP_ENCRYPTION_KEY": secrets.token_urlsafe(32),
    }
    file.write_text(json.dumps(keys), encoding="utf-8")
    return keys


def configure() -> Path:
    data = _data_dir()
    port = os.environ.get("RIBDIGI_LOCAL_PORT", "47840")
    origin = os.environ.get("RIBDIGI_LOCAL_ORIGIN", "http://127.0.0.1:47831")
    os.environ.update(_keys(data))
    os.environ["RIBDIGI_LOCAL_EDITION"] = "1"  # tells the sign-in page this computer holds one company (see licence_activation_api)
    os.environ.update(
        DATABASE_URL=f"sqlite+aiosqlite:///{(data / 'ribdigi-local.db').as_posix()}",
        DESK_DATABASE_URLS="",
        RATE_LIMIT_BACKEND="memory",
        APP_ENV="development",
        CORS_ORIGINS=origin,
        MEDIA_DIR=str(data / "media"),
        BACKUP_DIR=str(data / "backups"),
        METRICS_ENABLED="false",
        LOG_LEVEL="WARNING",
        RIBDIGI_LOCAL_PORT=port,
    )
    for sub in ("media", "backups"):
        (data / sub).mkdir(exist_ok=True)
    _start_from_template(data)
    return data


def _start_from_template(data: Path) -> None:
    """First start: copy the empty database that was built with the installer. Creating its ~400 tables here takes
    about 35 seconds; copying the file takes a moment. Nothing changes when the database already exists."""
    db = data / "ribdigi-local.db"
    template = Path(__file__).resolve().parent.parent / "template.db"
    if template.exists() and not (db.exists() and db.stat().st_size > 0):
        shutil.copyfile(template, db)


async def _apply_store_limit(db, m) -> None:
    """A licence with a plan limits the branches (stores). The app sends the number at every start; without it nothing changes."""
    raw = os.environ.get("RIBDIGI_LOCAL_MAX_STORES", "").strip()
    if not raw.isdigit() or int(raw) < 1:
        return
    from sqlalchemy import select

    tenant = (await db.execute(select(m.Tenant).limit(1))).scalar_one_or_none()
    if tenant is not None and tenant.max_stores_override != int(raw):
        tenant.max_stores_override = int(raw)
        await db.commit()


async def prepare() -> None:
    from sqlalchemy import func, select

    from app import models as m
    from app.db import SessionLocal, engine
    from app.rbac import permissions_for_role
    from app.security import hash_password

    async with engine.begin() as conn:
        await conn.run_sync(m.Base.metadata.create_all)
    try:  # adds columns a newer version needs to an older database; never drops anything
        from app.schema_align import align_async_engine

        await align_async_engine(engine)
    except Exception as exc:  # the till must still start
        print(f"schema align skipped: {exc}", file=sys.stderr, flush=True)

    async with SessionLocal() as db:
        if (await db.execute(select(func.count()).select_from(m.Tenant))).scalar_one():
            await _apply_store_limit(db, m)
            return
        env = os.environ
        name = env.get("RIBDIGI_LOCAL_COMPANY", "").strip()
        slug = env.get("RIBDIGI_LOCAL_SLUG", "").strip().lower()
        email = env.get("RIBDIGI_LOCAL_ADMIN_EMAIL", "").strip().lower()
        password = env.get("RIBDIGI_LOCAL_ADMIN_PASSWORD", "")
        if not (name and slug and email and password):
            raise SystemExit("first start needs the company, code, administrator email and password")
        now = datetime.utcnow()
        tenant = m.Tenant(
            slug=slug, company_name=name, status="active",
            industry=env.get("RIBDIGI_LOCAL_INDUSTRY", "retail") or "retail",
            package_code="enterprise", max_stores_override=10,
            # Lifetime: paid once, never lapses. No trial, a far-off end that no lapse check reaches.
            subscription_term_unit="lifetime", subscription_term_value=1,
            subscription_starts_at=now, subscription_ends_at=datetime(2099, 12, 31),
        )
        db.add(tenant)
        await db.flush()
        db.add(m.User(
            tenant_id=tenant.id, email=email, full_name="Administrator",
            password_hash=hash_password(password), role="company_admin", email_verified=True,
            permissions=permissions_for_role("company_admin"),
        ))
        await db.commit()
        await _apply_store_limit(db, m)


def main() -> None:
    configure()
    sys.path.insert(0, os.getcwd())
    asyncio.run(prepare())
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=int(os.environ["RIBDIGI_LOCAL_PORT"]), log_level="warning")


if __name__ == "__main__":
    main()
