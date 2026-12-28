"""Keep secret links out of the server's access log.

Uvicorn writes every request line, with its query string, to the container log. Some addresses are
themselves the key (a menu, calendar, cart or order-tracking link) or carry one in the query.
The client address, method, rest of the path and status stay, so incidents can still be traced.
"""

from __future__ import annotations

import logging
import re

_HIDDEN = "[hidden]"
_PATHS = re.compile(
    r"(/api/v1/(?:public/menu|hotel-calendar|storefront/cart|storefront/orders|public/restaurant-site/[^/?]+/table)/)"
    r"(?!\{)[^/?]+"
)
_QUERY = re.compile(
    r"([?&](?:[a-z_.]*token|password|secret|code|key|api_key)=)[^&]*", re.I
)
_EMAIL_LINK = re.compile(r"([?&][et]=)[^&]*")


def redact(path: str) -> str:
    path = _PATHS.sub(lambda m: m.group(1) + _HIDDEN, path)
    path = _QUERY.sub(lambda m: m.group(1) + _HIDDEN, path)
    if "/email/" in path:
        path = _EMAIL_LINK.sub(lambda m: m.group(1) + _HIDDEN, path)
    return path


class AccessLogRedactor(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        # uvicorn.access: (client, method, path with query, http version, status)
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            record.args = (args[0], args[1], redact(args[2]), args[3], args[4])
        return True


def install() -> None:
    logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, AccessLogRedactor) for f in logger.filters):
        logger.addFilter(AccessLogRedactor())
