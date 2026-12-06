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

## Measured (Docker Postgres 16 + Redis 7 on a Windows dev PC)
Data: one tenant with 100k products, 400k invoices, 800k POS sales, 1.5M stock movements, 300k journals /
600k journal lines, 800k audit rows (second small tenant alongside). Postgres, two uvicorn workers and the
load generator all share one PC, so absolute throughput is a floor, not a production number.

### Index effect (`EXPLAIN (ANALYZE)`, best of 3, same data with and without migration 0255)
| Query | Before | After |
|---|---|---|
| Product search ILIKE name/sku/barcode | 130.8 ms (seq scan) | 1.2 ms (trigram GIN) |
| Product list by name, active | 26.1 ms | 0.3 ms |
| Product list by name (inventory page) | 37 ms | 0.4 ms (`ix_products_tenant_name`) |
| Invoice list newest 50 | 47.1 ms | 0.2 ms |
| Invoice list by status | 30.3 ms | 2.0 ms |
| POS sales last 30 days (dashboard) | 78.6 ms | 10.5 ms |
| Stock movements newest 100 | 144.4 ms | 0.2 ms |
| Stock history for a product | 63.5 ms | 0.1 ms |
| Ledger lines for an account | 30.7 ms | 12.1 ms |
| Journal list newest | 34.9 ms | 0.3 ms |
| Audit log newest 200 | 77.0 ms | 0.4 ms |
Migration 0255 verified on an empty database: all indexes created, trigram ones are GIN.

### Code fixes found by running on real data
- **Dashboard build** loaded every invoice and POS sale into Python. Now grouped/summed by the database;
  only rows needing currency conversion are converted one by one. Output compared field by field with
  the original code on the same data: identical (apart from the timestamp). Cold build 36-65 s -> 7 s
  (9.5 s vs 49.6 s on another run); all-time sales total alone 24.1 s -> 1.4 s. Product names/costs are
  fetched only for products that sold, not the whole catalogue.
- **`GET /sales/invoices`** was unbounded with two queries per invoice. A 400k-invoice tenant timed out at 60 s.
  Now batched, paged (`limit` default 2000, max 5000, `offset`; `X-Has-More`, `X-Result-Limit` headers).
  Default page: 668 ms; `limit=50`: 37 ms. **UI follow-up:** the Sales screen still loads the default page and
  filters client-side; add "load older" using `X-Has-More`.
- **Product list search** wrapped barcode in `COALESCE`, which defeats the trigram index. Removed (same results).
- **Cache**: single-flight inside a worker plus a Redis lock across workers, so a busy dashboard is rebuilt once,
  not once per waiting request. 800 concurrent cold requests over 8 tenants -> 4-8 loads, no data mixing.

### Live API, tenant isolation (real Redis, two tenants, same time)
120 mixed concurrent dashboard calls from two tenants: every response contained only its own tenant's rows;
Redis keys are separate per tenant (`ribdigi:cache:v1:<tenant>:dashboard`).

### Live API load (two workers, concurrency 20-60)
Every endpoint tops out around 45-60 req/s on this PC, even `/health` (63 req/s at c=60), so that ceiling is the
test machine, not the database. Products list at c=60: 4.2 req/s before the index -> ~45 req/s after.
Cached dashboard: 21 ms sequential.

### Stale-while-revalidate dashboard (second round)
After the TTL (`DASHBOARD_CACHE_TTL_SECONDS`, 45 s) the previous dashboard is still served for
`DASHBOARD_STALE_SECONDS` (60 s) while one worker rebuilds it in the background with its own database session.
Measured on a warm two-worker server (TTL 15 s for the test): expired requests answered in 34-41 ms with the
previous figures (the screen's `generated_at` shows their age); the next read has the rebuilt figures. Before,
every expiry made one caller wait ~7 s. A failed rebuild keeps serving the old copy until the stale window ends.
Figures can therefore trail by up to TTL + stale (105 s by default); set `DASHBOARD_STALE_SECONDS=0` to turn it off.
The very first load after a restart, or after nobody has opened the dashboard for TTL + stale, still builds in-request.

## Known limits / still open
- A dashboard rebuild for a very large tenant (7 s) is still Python work on one worker's event loop, so other
  requests on that worker can be slowed while it runs (users no longer wait for it themselves). Moving rebuilds to
  Celery or reducing the product-stock scan (100k rows) would remove this.
- `credit.ar_aging` still loads every open invoice; fine for normal open sets (thousands), slow for hundreds of thousands.
- Not measured: browser metrics (LCP/INP/CLS), slow-device/slow-network behaviour, RabbitMQ/Celery under load,
  table partitioning (no table is large enough to justify it yet; revisit past ~10M rows), multiple API instances behind a load balancer.

## Operator notes
- Redis runs `allkeys-lru` and is shared by rate limiting and cache. Fine now (cache generations are clock-seeded),
  but give Redis enough memory that rate-limit counters are not evicted.
- Keep `UVICORN_WORKERS x (DB_POOL_SIZE + DB_MAX_OVERFLOW)` below Postgres `max_connections` minus Celery/admin headroom.
- On big tables create the 0255 indexes by hand with `CREATE INDEX CONCURRENTLY` first.

## Remaining for a staging server
Baseline + after: LCP/INP/CLS, API p95, `EXPLAIN (ANALYZE, BUFFERS)` on invoice/stock-movement/ledger lists,
concurrent-POS and multi-tenant cache load tests, Postgres lock/long-transaction review (`pg_stat_activity`),
partitioning decision from real row counts, slow-device/network tests, load balancing of API instances.
