"""Every route with retry protection must also be one the web app sends a key to."""

from __future__ import annotations

import re
from pathlib import Path

from app.api import api

SOURCE = Path(__file__).resolve().parents[2] / "frontend" / "lib" / "retryKey.ts"


def _guarded_routes() -> list[str]:
    found = []

    def walk(routes, prefix):
        for route in routes:
            inner = getattr(route, "original_router", None)
            if inner is not None:
                extra = getattr(getattr(route, "include_context", None), "prefix", "") or ""
                walk(inner.routes, prefix + extra)
            elif getattr(getattr(route, "endpoint", None), "__idempotent_route__", None):
                found.append(prefix + route.path)

    walk(api.routes, "")
    return found


def test_web_app_sends_a_key_to_every_protected_route():
    block = SOURCE.read_text(encoding="utf-8").split("const GUARDED: RegExp[] = [")[1].split("];")[0]
    rules = [re.compile(line.strip().rstrip(",")[1:-1].replace(r"\/", "/")) for line in block.splitlines() if line.strip()]
    routes = _guarded_routes()
    assert len(routes) >= 30, routes
    for path in routes:
        sample = re.sub(r"\{[^}]+\}", "abc", path.removeprefix("/api/v1"))
        assert any(r.search(sample) for r in rules), f"{path} is not in retryKey.ts"
