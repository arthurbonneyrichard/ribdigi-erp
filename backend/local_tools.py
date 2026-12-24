"""Helpers the desktop shell runs with the bundled Python (lifetime edition).

  python local_tools.py snapshot <database file> <output file>
  python local_tools.py export <data folder> <output json file>

`snapshot` makes a consistent copy of the live SQLite database (SQLite's own online backup), so a backup can be taken
while the app is running and in use.
"""
from __future__ import annotations

import sqlite3
import sys


def snapshot(src: str, dest: str) -> None:
    source = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    try:
        target = sqlite3.connect(dest)
        try:
            source.backup(target)
            ok = target.execute("PRAGMA integrity_check").fetchone()[0]
            if ok != "ok":
                raise SystemExit(f"integrity check failed: {ok}")
        finally:
            target.close()
    finally:
        source.close()


def export_company(data_dir: str, dest: str) -> None:
    """The company's records as the server's own logical export (the same one its backups use), as plain JSON.
    The desktop app seals it with a password before it leaves the computer."""
    import asyncio
    import json
    import os
    from pathlib import Path

    import local_edition

    os.environ["RIBDIGI_LOCAL_DATA"] = data_dir
    local_edition.configure()
    sys.path.insert(0, os.getcwd())

    async def run() -> dict:
        from sqlalchemy import select

        from app import backup as backup_svc
        from app import models as m
        from app.db import SessionLocal

        async with SessionLocal() as db:
            tenant = (await db.execute(select(m.Tenant).limit(1))).scalar_one()
            payload, _counts = await backup_svc.collect_tenant_payload(db, tenant.id)
            return payload

    payload = asyncio.run(run())
    from app import backup as backup_svc

    Path(dest).write_text(json.dumps(payload, default=backup_svc._json_default), encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "snapshot":
        snapshot(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 4 and sys.argv[1] == "export":
        export_company(sys.argv[2], sys.argv[3])
    else:
        raise SystemExit("usage: local_tools.py snapshot <database> <output> | export <data folder> <output>")
