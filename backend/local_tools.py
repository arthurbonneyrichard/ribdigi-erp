"""Helpers the desktop shell runs with the bundled Python (lifetime edition).

  python local_tools.py snapshot <database file> <output file>
  python local_tools.py export <data folder> <output json file>
  python local_tools.py cert <output folder> <address or name> [<address or name> ...]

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


def make_certificate(out_dir: str, names: list[str]) -> None:
    """A self-signed certificate for the shop's own network (other devices reach this PC by its local address).
    Written as key.pem and cert.pem in the folder. It names the addresses given, so a browser's warning is only about
    trust, never about a wrong name. Valid for 5 years."""
    import datetime
    import ipaddress
    from pathlib import Path

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    san: list[x509.GeneralName] = []
    for name in names:
        try:
            san.append(x509.IPAddress(ipaddress.ip_address(name)))
        except ValueError:
            san.append(x509.DNSName(name))
    if not san:
        raise SystemExit("cert needs at least one address or name")
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Ribdigi ERP (this shop)")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=365 * 5))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "key.pem").write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    (out / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "snapshot":
        snapshot(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 4 and sys.argv[1] == "export":
        export_company(sys.argv[2], sys.argv[3])
    elif len(sys.argv) >= 4 and sys.argv[1] == "cert":
        make_certificate(sys.argv[2], sys.argv[3:])
    else:
        raise SystemExit("usage: local_tools.py snapshot <database> <output> | export <data folder> <output> | cert <folder> <address>...")
