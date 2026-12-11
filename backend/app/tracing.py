"""Optional OpenTelemetry request tracing.

Off unless OTEL_EXPORTER_OTLP_ENDPOINT is set, and a missing/broken exporter never affects a request.
One span per HTTP request plus SQLAlchemy statement timing, carrying the request id so a trace can
be matched to the JSON request log. Tenant id is recorded as an internal attribute only.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger("ribdigi.tracing")
_tracer = None


def setup(app, sync_engine=None) -> bool:
    global _tracer
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if not endpoint:
        return False
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased

        ratio = float(os.environ.get("OTEL_TRACES_SAMPLER_ARG", "0.1") or 0.1)
        provider = TracerProvider(
            resource=Resource.create({"service.name": os.environ.get("OTEL_SERVICE_NAME", "ribdigi-api")}),
            sampler=ParentBased(TraceIdRatioBased(max(0.0, min(1.0, ratio)))),
        )
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        trace.set_tracer_provider(provider)
        _tracer = trace.get_tracer("ribdigi")
    except Exception:  # noqa: BLE001 - tracing is optional
        log.exception("tracing disabled: setup failed")
        return False
    app.add_middleware(TraceMiddleware)
    if sync_engine is not None:
        _instrument_sql(sync_engine)
    return True


class TraceMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or _tracer is None:
            await self.app(scope, receive, send)
            return
        status = {"code": 0}

        async def _send(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        with _tracer.start_as_current_span(f"{scope['method']} {scope['path']}") as span:
            try:
                await self.app(scope, receive, _send)
            finally:
                route = scope.get("route")
                span.set_attribute("http.route", getattr(route, "path", scope["path"]))
                span.set_attribute("http.status_code", status["code"])
                state = scope.get("state") or {}
                rid = state.get("request_id") if isinstance(state, dict) else None
                if rid:
                    span.set_attribute("request.id", str(rid))


def _instrument_sql(sync_engine) -> None:
    import time

    from sqlalchemy import event

    @event.listens_for(sync_engine, "before_cursor_execute")
    def _start(conn, cursor, statement, params, context, executemany):
        conn.info.setdefault("_q_start", []).append(time.perf_counter())

    @event.listens_for(sync_engine, "after_cursor_execute")
    def _end(conn, cursor, statement, params, context, executemany):
        started = conn.info["_q_start"].pop()
        ms = (time.perf_counter() - started) * 1000
        if _tracer is not None and ms >= 50:
            with _tracer.start_as_current_span("db.query") as span:
                span.set_attribute("db.duration_ms", round(ms, 1))
                span.set_attribute("db.statement", statement[:200])
