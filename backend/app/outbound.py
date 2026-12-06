"""Outbound HTTP guard: tenant-supplied URLs (webhooks, bank feeds, shop connectors) must reach the public internet.

The URL validators reject private hosts by name. This also resolves the name when the request is sent,
so a public-looking hostname that points at a private address (or is rebound to one) is refused too.
`public_transport()` closes the DNS-rebind gap: the connection is made to the address that was checked,
not to a second lookup. Outside production, localhost stays allowed for local development and tests.
"""
import asyncio
import ipaddress
import socket
from urllib.parse import urlparse

import httpcore
import httpx
from fastapi import HTTPException

from app.config import settings


def _production() -> bool:
    return (settings.APP_ENV or "").strip().lower() == "production"


async def assert_public_destination(url: str) -> None:
    """Raise 400 when a production request would go to a loopback, private, link-local or reserved address."""
    if not _production():
        return
    parsed = urlparse(url or "")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if parsed.scheme not in {"http", "https"} or not host:
        raise HTTPException(status_code=400, detail="Outbound URL must be an absolute http(s) URL")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    await _resolve_public(host, port)


async def _resolve_public(host: str, port: int) -> str:
    """Resolve host and return one address, refusing the lot if any address is not public."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise HTTPException(status_code=400, detail="Outbound URL host does not resolve") from exc
    if not infos:
        raise HTTPException(status_code=400, detail="Outbound URL host does not resolve")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise HTTPException(status_code=400, detail="Outbound URL must not target a private or local address")
    return infos[0][4][0]


# The platform's own services. A company-chosen address must never reach them, whatever the host.
BLOCKED_SERVICE_PORTS = frozenset({22, 2375, 2376, 3000, 5432, 5672, 6379, 8000, 9000, 9001, 11211, 15672, 27017})
# Where a mail server listens.
SMTP_PORTS = frozenset({25, 465, 587, 2525})


def _allowed_lan() -> list:
    """Private networks the operator lets companies print to (an on-premises install)."""
    nets = []
    for part in (settings.LAN_DEVICE_ALLOWLIST or "").split(","):
        if part.strip():
            nets.append(ipaddress.ip_network(part.strip(), strict=False))
    return nets


def _addresses(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise OSError("Address does not resolve") from exc
    if not infos:
        raise OSError("Address does not resolve")
    return [info[4][0] for info in infos]


def lan_device_address(host: str, port: int) -> str:
    """The address to connect to for a receipt printer or cash drawer. OSError when not allowed.

    On a hosted server a "private" address is the server's own network, not the shop's, so in
    production only public addresses and the operator's allow-list are reached.
    """
    if int(port) in BLOCKED_SERVICE_PORTS:
        raise OSError("That port is not allowed for a printer or drawer")
    if not _production():
        return host
    allowed = _allowed_lan()
    found = _addresses(host, port)
    for raw in found:
        ip = ipaddress.ip_address(raw)
        if not ip.is_global and not any(ip in net for net in allowed):
            raise OSError("That address is not allowed. Use the print agent for a printer in the shop.")
    return found[0]


def assert_company_smtp_target(host: str, port: int) -> None:
    """A company's own mail server must be a public host on a mail port. OSError when not."""
    if not _production():
        return
    if int(port) not in SMTP_PORTS:
        raise OSError("Mail server port must be 25, 465, 587 or 2525")
    for raw in _addresses(host, port):
        if not ipaddress.ip_address(raw).is_global:
            raise OSError("Mail server must be a public address")


class _PublicOnlyBackend(httpcore.AsyncNetworkBackend):
    """Connects to the checked address. TLS still verifies the certificate against the original host name."""

    def __init__(self) -> None:
        self._inner = httpcore.AnyIOBackend()

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        try:
            ip = await _resolve_public(str(host).strip().lower().rstrip("."), int(port))
        except HTTPException as exc:
            raise httpcore.ConnectError(str(exc.detail)) from exc
        return await self._inner.connect_tcp(
            ip, port, timeout=timeout, local_address=local_address, socket_options=socket_options
        )

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise httpcore.ConnectError("Outbound requests may not use unix sockets")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def public_transport() -> httpx.AsyncHTTPTransport | None:
    """Transport for tenant-supplied URLs. None outside production (default transport)."""
    if not _production():
        return None
    transport = httpx.AsyncHTTPTransport()
    transport._pool._network_backend = _PublicOnlyBackend()
    return transport
