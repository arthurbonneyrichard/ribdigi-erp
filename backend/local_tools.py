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


def reset_admin(data_dir: str, action: str, email: str = "", password: str = "") -> dict:
    """Administrator password recovery for the lifetime edition, run by the desktop app on the main computer only.

      list  -> the company's administrators (name and email; never a hash)
      set   -> a new password for one administrator: every sign-in of theirs ends and any sign-in lock is lifted

    The new password follows the same strength rule as everywhere else. Only company administrators can be reset here
    (staff are reset by an administrator in Users), and each reset is written to the company's audit log."""
    import asyncio
    import os

    import local_edition

    os.environ["RIBDIGI_LOCAL_DATA"] = data_dir
    local_edition.configure()
    sys.path.insert(0, os.getcwd())

    async def run() -> dict:
        from datetime import datetime

        from fastapi import HTTPException
        from sqlalchemy import select

        from app import audit as audit_svc
        from app import auth_guard
        from app import models as m
        from app.db import SessionLocal
        from app.security import hash_password, validate_password_strength

        async with SessionLocal() as db:
            admins = (await db.execute(select(m.User).where(m.User.role == "company_admin").order_by(m.User.created_at))).scalars().all()
            if action == "list":
                return {"ok": True, "admins": [{"email": u.email, "name": u.full_name, "active": bool(u.is_active)} for u in admins]}
            if action != "set":
                return {"ok": False, "message": "Unknown action"}
            user = next((u for u in admins if u.email.lower() == email.strip().lower()), None)
            if user is None:
                return {"ok": False, "message": "That is not an administrator of this company."}
            try:
                validate_password_strength(password, role=user.role)
            except HTTPException as exc:
                return {"ok": False, "message": str(exc.detail)}
            user.password_hash = hash_password(password)
            user.is_active = True
            auth_guard.clear_after_password_reset(user)
            sessions = (await db.execute(select(m.AuthSession).where(m.AuthSession.user_id == user.id, m.AuthSession.revoked_at.is_(None)))).scalars().all()
            for s in sessions:
                s.revoked_at = datetime.utcnow()
            await audit_svc.record_event(
                db, tenant_id=user.tenant_id, user_id=user.id, module="auth", action="admin_password_reset_on_main_computer", entity="user",
                entity_id=user.id, details={"signed_out_sessions": len(sessions)},
            )
            await db.commit()
            return {"ok": True}

    return asyncio.run(run())


def make_certificate(out_dir: str, names: list[str]) -> None:
    """The certificates for the shop's own network.

    A small private certificate authority is made once (ca.pem + ca-key.pem; the key never leaves this PC). It may only vouch
    for private-network addresses and localhost, so even if another device trusts it, it cannot be used to impersonate a public
    website. The door's own certificate (cert.pem + key.pem) is signed by it and made again whenever the PC's addresses change;
    devices that installed ca.pem once keep trusting every new one. Named addresses go on the door's certificate."""
    import datetime
    import ipaddress
    import socket
    from pathlib import Path

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    san: list[x509.GeneralName] = []
    for name in names:
        try:
            san.append(x509.IPAddress(ipaddress.ip_address(name)))
        except ValueError:
            san.append(x509.DNSName(name))
    if not san:
        raise SystemExit("cert needs at least one address or name")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key_file, ca_file = out / "ca-key.pem", out / "ca.pem"

    if ca_key_file.exists() and ca_file.exists():
        ca_key = serialization.load_pem_private_key(ca_key_file.read_bytes(), password=None)
        ca_cert = x509.load_pem_x509_certificate(ca_file.read_bytes())
    else:
        ca_key = ec.generate_private_key(ec.SECP256R1())
        try:
            shop = socket.gethostname()[:40]
        except OSError:
            shop = "this PC"
        ca_name = x509.Name([
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Ribdigi ERP"),
            x509.NameAttribute(NameOID.COMMON_NAME, f"Ribdigi ERP shop network ({shop})"),
        ])
        private_nets = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8"]
        ca_cert = (
            x509.CertificateBuilder()
            .subject_name(ca_name)
            .issuer_name(ca_name)
            .public_key(ca_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=365 * 10))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(
                x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False, data_encipherment=False,
                              key_agreement=False, key_cert_sign=True, crl_sign=True, encipher_only=False, decipher_only=False),
                critical=True,
            )
            .add_extension(
                x509.NameConstraints(
                    permitted_subtrees=[x509.IPAddress(ipaddress.ip_network(n)) for n in private_nets] + [x509.DNSName("localhost")],
                    excluded_subtrees=None,
                ),
                critical=True,
            )
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256())
        )
        ca_key_file.write_bytes(
            ca_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        )
        ca_file.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))

    key = ec.generate_private_key(ec.SECP256R1())
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Ribdigi ERP (this shop)")]))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=800))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False, data_encipherment=False,
                          key_agreement=False, key_cert_sign=False, crl_sign=False, encipher_only=False, decipher_only=False),
            critical=True,
        )
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_cert.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    (out / "key.pem").write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    (out / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "snapshot":
        snapshot(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 4 and sys.argv[1] == "export":
        export_company(sys.argv[2], sys.argv[3])
    elif len(sys.argv) >= 4 and sys.argv[1] == "reset-admin":
        # reset-admin <data folder> list | reset-admin <data folder> set <email>   (the new password is read from stdin, never from the command line)
        import json

        who = sys.argv[4] if len(sys.argv) > 4 else ""
        pw = sys.stdin.read().rstrip("\r\n") if sys.argv[3] == "set" else ""
        print(json.dumps(reset_admin(sys.argv[2], sys.argv[3], who, pw)))
    elif len(sys.argv) >= 4 and sys.argv[1] == "cert":
        make_certificate(sys.argv[2], sys.argv[3:])
    else:
        raise SystemExit("usage: local_tools.py snapshot <database> <output> | export <data folder> <output> | reset-admin <data folder> list|set <email> | cert <folder> <address>...")
