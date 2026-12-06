# Performance pass, 6 Dec 2026

Scope honesty: done on a Windows dev PC with no Postgres, Redis, RabbitMQ or running Docker.
Everything below was verified by tests/profiling where stated; items marked **needs staging** were
not measured and must be before anyone quotes a speed-up.

## Changes
| Area | Change | Where |
|---|---|---|
| DB pool | Pool size/overflow/timeout/recycle from settings (`DB_POOL_*`), applied to main and desk engines | `app/db.py`, `app/config.py` |
| DB timeouts | `statement_timeout` 30 s and `lock_timeout` 10 s for API processes (asyncpg server settings). Celery workers exempt (backups/payroll) | `app/db.py` |
| Read cache | Tenant-scoped Redis cache: tenant id mandatory in key, JSON only, fail-open, generation invalidation (clock-seeded so an evicted key never revives old entries), hit/miss metrics `ribdigi_cache_events_total` | `app/cache.py`, `app/metrics.py` |
| Dashboard | `/dashboard` cached 20 s, key = tenant + desk + store scope | `app/api.py` |
| Indexes | Composite `(tenant_id, …)` indexes + pg_trgm on product name/SKU/barcode. Postgres only, idempotent | `alembic/.../20261206_0255_performance_indexes.py` |
| Event loop | Billing gateway (sync httpx, up to 20 s) now runs in a worker thread for checkout, charge and connection test | `app/saas_billing.py`, `app/billing_gateway_setup.py` |
| Celery | `worker_max_tasks_per_child=1000` to recycle leaky workers | `app/celery_app.py` |
| Tracing | Optional OpenTelemetry (OTLP) request + slow-query spans; off unless `OTEL_EXPORTER_OTLP_ENDPOINT` set; `OTEL_TRACES_SAMPLER_ARG` default 0.1 | `app/tracing.py` |
| Frontend | Long cache headers for `/fonts`, `/brand` | `frontend/next.config.mjs` |

## Reviewed, no change needed
- Gzip on; every external HTTP call already has a timeout; POS checkout idempotent (`client_request_id`);
  POS search aborts stale requests and has an offline catalogue cache; product list and trial balance batch their lookups.

## Measured
- Dashboard cache on/off, in-process SQLite: both ~42 ms. SQLite with an empty tenant cannot show the
  gain (the build is trivial and time is thread hops). The cache hit ratio was 97% in the 30-request run.
  **Real gain needs staging with a large tenant on Postgres.**

## Operator notes
- Redis runs `allkeys-lru` and is shared by rate limiting and cache. Fine now (cache generations are clock-seeded),
  but give Redis enough memory that rate-limit counters are not evicted.
- Keep `UVICORN_WORKERS x (DB_POOL_SIZE + DB_MAX_OVERFLOW)` below Postgres `max_connections` minus Celery/admin headroom.
- On big tables create the 0255 indexes by hand with `CREATE INDEX CONCURRENTLY` first.

## Still to do on staging
Baseline + after: LCP/INP/CLS, API p95, `EXPLAIN (ANALYZE, BUFFERS)` on invoice/stock-movement/ledger lists,
concurrent-POS and multi-tenant cache load tests, Postgres lock/long-transaction review (`pg_stat_activity`),
partitioning decision from real row counts, slow-device/network tests, load balancing of API instances.
