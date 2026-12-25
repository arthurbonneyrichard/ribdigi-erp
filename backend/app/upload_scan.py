"""Upload safety checks beyond the file-type signature (security phase 6).

An upload is refused and kept in quarantine (never served, never under a company's media key) when
it carries: a known test-virus string (EICAR), an executable or script header, a script tag or PHP
tag hidden inside an image or PDF (a "polyglot"), or, for a PDF, active content (JavaScript, launch
actions, embedded files). When ``CLAMAV_HOST`` is set the bytes are also streamed to a ClamAV daemon.

Honest limit: without ClamAV this is pattern checking, not a full malware engine. It stops the
common web-upload tricks; it does not find unknown malware inside a normal-looking image or PDF.
"""

from __future__ import annotations

import json
import logging
import re
import socket
import struct
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app import storage
from app.config import settings

logger = logging.getLogger(__name__)

# Set by SecurityDefenseMiddleware so code without a request in hand can still say who did it.
request_context: ContextVar[dict | None] = ContextVar("ribdigi_request_ctx", default=None)

EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
_EXEC_HEADERS = (b"MZ", b"\x7fELF", b"#!", b"\xca\xfe\xba\xbe", b"PK\x03\x04")  # exe, elf, script, java/macho, zip
_ACTIVE_TAGS = re.compile(rb"<\?php|<script\b|<%@|<%=|javascript:|\bon(error|load)\s*=", re.I)
_PDF_ACTIVE = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFile|RichMedia|XFA)\b|/OpenAction\b[^>]{0,200}/(JavaScript|JS|Launch)", re.I)


@dataclass
class Finding:
    code: str
    reason: str


def scan_bytes(data: bytes, content_type: str) -> Finding | None:
    if EICAR in data:
        return Finding("malware_signature", "Known test-virus signature (EICAR)")
    if data[:4] in _EXEC_HEADERS or data[:2] in _EXEC_HEADERS:
        return Finding("executable", "Executable or script header in an image/document upload")
    if content_type == "application/pdf":
        if _PDF_ACTIVE.search(data):
            return Finding("pdf_active_content", "PDF contains JavaScript, a launch action or an embedded file")
    elif _ACTIVE_TAGS.search(data):
        return Finding("polyglot", "Script or server-code tag hidden inside an image")
    return None


def _clamd(data: bytes) -> Finding | None:
    host = (settings.CLAMAV_HOST or "").strip()
    if not host:
        return None
    try:
        with socket.create_connection((host, int(settings.CLAMAV_PORT)), timeout=8) as s:
            s.sendall(b"zINSTREAM\0")
            for i in range(0, len(data), 65536):
                chunk = data[i:i + 65536]
                s.sendall(struct.pack("!I", len(chunk)) + chunk)
            s.sendall(struct.pack("!I", 0))
            reply = s.recv(4096).decode("utf-8", "ignore").strip("\0\n ")
    except Exception:
        logger.warning("ClamAV unreachable")
        if settings.UPLOAD_SCAN_FAIL_CLOSED:
            return Finding("scanner_unavailable", "Virus scanner unavailable and uploads are set to fail closed")
        return None
    if reply.endswith("FOUND"):
        return Finding("malware_signature", f"ClamAV: {reply.split(':', 1)[-1].replace('FOUND', '').strip()}")
    return None


def scan(data: bytes, content_type: str) -> Finding | None:
    return scan_bytes(data, content_type) or _clamd(data)


def quarantine(data: bytes, *, tenant_id: str, filename: str | None, finding: Finding) -> str:
    """Keep the bytes where nothing can serve them, with a small note of who and why."""
    root = storage.media_root() / "_quarantine"
    root.mkdir(parents=True, exist_ok=True)
    qid = datetime.utcnow().strftime("%Y%m%dT%H%M%S") + "-" + __import__("uuid").uuid4().hex[:10]
    (root / f"{qid}.bin").write_bytes(data)
    ctx = request_context.get() or {}
    (root / f"{qid}.json").write_text(json.dumps({
        "tenant_id": tenant_id, "filename": storage.sanitize_filename(filename), "finding": finding.code,
        "reason": finding.reason, "ip": ctx.get("ip"), "size": len(data),
        "at": datetime.utcnow().isoformat(),
    }), encoding="utf-8")
    try:
        Path(root / f"{qid}.bin").chmod(0o600)
    except OSError:
        pass
    return qid


async def report(*, tenant_id: str, filename: str | None, finding: Finding, qid: str) -> None:
    """Security event + alert. Own session: the upload request is about to fail and roll back."""
    from app import db as db_mod
    from app import security_events

    ctx = request_context.get() or {}
    try:
        async with db_mod.SessionLocal() as db:
            await security_events.record(
                db, category="malicious_upload", severity="high", ip_address=ctx.get("ip"),
                endpoint=ctx.get("path"), tenant_id=tenant_id,
                reason=f"Upload refused and quarantined: {finding.reason}",
                response=f"File kept in quarantine ({qid}); upload rejected",
                details={"file": storage.sanitize_filename(filename), "finding": finding.code},
            )
            await db.commit()
    except Exception:
        logger.exception("upload security event not recorded")
