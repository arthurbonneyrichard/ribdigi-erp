"""ZKTeco push endpoints: per-IP limits, unknown-serial guessing limit, optional IP allow-list."""

from __future__ import annotations

import pytest

from app.rate_limit import rate_limiter
from app.config import settings

pytestmark = pytest.mark.asyncio


@pytest.fixture
def _memory_limits(client, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_BACKEND", "memory", raising=False)
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True, raising=False)
    rate_limiter.reset_for_tests()
    yield
    rate_limiter.reset_for_tests()


async def test_unknown_serial_guessing_is_limited(client, _memory_limits, monkeypatch):
    ac, _seed = client
    monkeypatch.setattr(settings, "AUTH_IP_DEVICE_UNKNOWN_LIMIT", 3)
    codes = [(await ac.get(f"/iclock/cdata?SN=GUESS{i}&options=all")).status_code for i in range(5)]
    assert codes[:3] == [404, 404, 404]
    assert codes[3] == 429 and codes[4] == 429


async def test_device_ip_allow_list(client, _memory_limits, monkeypatch):
    ac, _seed = client
    monkeypatch.setattr(settings, "BIOMETRIC_ALLOWED_IPS", "203.0.113.0/24")
    assert (await ac.get("/iclock/cdata?SN=ANY&options=all")).status_code == 403
    monkeypatch.setattr(settings, "BIOMETRIC_ALLOWED_IPS", "")
    assert (await ac.get("/iclock/cdata?SN=ANY&options=all")).status_code == 404
