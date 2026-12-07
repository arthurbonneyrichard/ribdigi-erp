"""Meta WhatsApp Cloud API client for Ribdigi House's own numbers.

Official Graph API only. The app secret and webhook verify token come from the environment; each
number's access token is entered by the software owner, stored encrypted and never returned.
"""

from __future__ import annotations

import hashlib
import hmac
import ssl
from functools import lru_cache

import certifi
import httpx

from app.config import settings
from app.secret_keys import secret_fernet

MAX_MEDIA_BYTES = 16 * 1024 * 1024
# Tests put an httpx.MockTransport here; production leaves it None.
transport: httpx.AsyncBaseTransport | None = None


class WhatsAppError(Exception):
    """Meta refused or could not be reached. The message is safe to show to staff."""

    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        # Meta's error number, which says whether to wait, give up or stop sending.
        self.code = code


def encrypt_token(plain: str) -> str:
    return secret_fernet(b"ribdigi-house-whatsapp-v1").encrypt(plain.encode()).decode("ascii")


def decrypt_token(token: str) -> str:
    try:
        return secret_fernet(b"ribdigi-house-whatsapp-v1").decrypt(token.encode("ascii")).decode()
    except Exception as exc:  # noqa: BLE001
        raise WhatsAppError("The saved access token cannot be read. Reconnect the number.") from exc


def signature_ok(raw_body: bytes, header: str | None) -> bool:
    """Meta signs the exact bytes it sends with the app secret (X-Hub-Signature-256)."""
    secret = (settings.WHATSAPP_APP_SECRET or "").strip()
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), header[7:].strip().encode("utf-8", "ignore"))


def _error_text(response: httpx.Response) -> str:
    try:
        error = response.json().get("error") or {}
        detail = (error.get("error_data") or {}).get("details")
        message = " ".join(str(part) for part in (error.get("message"), detail) if part)
    except ValueError:
        message = ""
    return (message or f"WhatsApp returned HTTP {response.status_code}")[:480]


def _error_code(response: httpx.Response) -> int | None:
    try:
        return int((response.json().get("error") or {}).get("code"))
    except (ValueError, TypeError, AttributeError):
        return None


@lru_cache(maxsize=1)
def _tls() -> ssl.SSLContext:
    """Built once: loading the certificates for every message stalls the server."""
    return ssl.create_default_context(cafile=certifi.where())


async def _send(method: str, url: str, token: str, **kwargs) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=20, transport=transport, verify=_tls()) as client:
            response = await client.request(method, url, headers={"Authorization": f"Bearer {token}"}, **kwargs)
    except httpx.HTTPError as exc:
        raise WhatsAppError("Could not reach WhatsApp. Try again.") from exc
    if response.status_code >= 400:
        raise WhatsAppError(_error_text(response), _error_code(response))
    return response


async def _graph(method: str, path: str, token: str, **kwargs) -> dict:
    base = settings.WHATSAPP_GRAPH_URL.rstrip("/")
    response = await _send(method, f"{base}/{path}", token, **kwargs)
    try:
        return response.json()
    except ValueError as exc:
        raise WhatsAppError("WhatsApp sent an unreadable reply") from exc


async def number_details(phone_number_id: str, token: str) -> dict:
    return await _graph("GET", phone_number_id, token, params={"fields": "display_phone_number,verified_name,quality_rating"})


async def subscribe_app(waba_id: str, token: str) -> None:
    """Ask Meta to deliver this business account's events to our webhook."""
    await _graph("POST", f"{waba_id}/subscribed_apps", token)


async def templates(waba_id: str, token: str) -> list[dict]:
    body = await _graph("GET", f"{waba_id}/message_templates", token, params={"fields": "name,language,status,category,components", "limit": 200})
    return body.get("data") or []


async def create_template(waba_id: str, token: str, payload: dict) -> dict:
    """Submit a template to Meta for review."""
    return await _graph("POST", f"{waba_id}/message_templates", token, json=payload)


async def send_message(phone_number_id: str, token: str, to: str, content: dict, *, reply_to: str | None = None) -> str:
    payload = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, **content}
    if reply_to:
        payload["context"] = {"message_id": reply_to}
    body = await _graph("POST", f"{phone_number_id}/messages", token, json=payload)
    try:
        return str(body["messages"][0]["id"])
    except (KeyError, IndexError, TypeError) as exc:
        raise WhatsAppError("WhatsApp did not confirm the message") from exc


async def upload_media(phone_number_id: str, token: str, data: bytes, mime: str, filename: str) -> str:
    body = await _graph(
        "POST",
        f"{phone_number_id}/media",
        token,
        data={"messaging_product": "whatsapp", "type": mime},
        files={"file": (filename, data, mime)},
    )
    media_id = body.get("id")
    if not media_id:
        raise WhatsAppError("WhatsApp did not accept the file")
    return str(media_id)


async def download_media(media_id: str, token: str) -> tuple[bytes, str]:
    info = await _graph("GET", media_id, token)
    url = str(info.get("url") or "")
    # The address comes back from Meta; never send the token anywhere else.
    host = httpx.URL(url).host if url.startswith("https://") else ""
    if not any(host == d or host.endswith("." + d) for d in ("facebook.com", "fbsbx.com", "fbcdn.net", "whatsapp.net")):
        raise WhatsAppError("WhatsApp returned an unexpected media address")
    if int(info.get("file_size") or 0) > MAX_MEDIA_BYTES:
        raise WhatsAppError("That file is larger than 16 MB")
    response = await _send("GET", url, token)
    if len(response.content) > MAX_MEDIA_BYTES:
        raise WhatsAppError("That file is larger than 16 MB")
    return response.content, str(info.get("mime_type") or response.headers.get("content-type") or "application/octet-stream")
