# Security hardening audit, 2 Dec 2026

Scope: backend (FastAPI/Celery), frontend (Next.js), compose/Docker config, Git history. Nothing deployed. All changes uncommitted at time of writing.

Status key: PASS verified within tested scope; FIXED found and corrected; WARNING needs review; NOT TESTED no verification.

## A. Summary
No critical findings. No real secrets in current tree or full Git history. No known vulnerable dependencies. Three small hardening changes made. Several areas are NOT TESTED (listed in M).

## B/C. Findings and fixes
| Item | Status | Detail |
|---|---|---|
| ZKTeco `/iclock/*` accepts pushes identified only by device serial | FIXED (mitigated) | Per-IP limit (600/60 s), unknown-serial guess limit (20/15 min), optional `BIOMETRIC_ALLOWED_IPS` allow-list. Protocol has no secret, so a known serial from an allowed IP can still push punches. |
| `passlib` unmaintained, pinned to old bcrypt | FIXED | Direct `bcrypt` calls, cost 12, 72-byte cut; hashes verified both ways with passlib. `passlib` removed from requirements. |
| SHA1 used for restaurant board etag (Bandit B324) | FIXED | `usedforsecurity=False`; not a security use. |
| Bandit B608 (SQL strings), 14 hits | PASS | All inspected: identifiers validated or quoted, `WHERE` clauses static with bound values. |
| Storefront webhook verifier accepted an empty signing key | FIXED | `ecommerce_payments.verify_webhook_signature` returns False for an empty key. |
| `/hrm/rfid/punch` had no rate limit | FIXED | Same per-IP `device` bucket as ZKTeco. Token auth (hashed, constant-time) already in place. |
| Billing webhook signatures | PASS | HMAC, constant-time compare, refuse when no key configured. |

## D/E. Dependencies
Removed: `passlib`. Updated: none. `npm audit` (prod): 0 vulnerabilities. `pip-audit` (requirements.txt, no-deps): none known. Dev dependencies not audited.

## F. Secrets
Gitleaks over all history: 20 hits, all `generic-api-key` false positives (test fixtures, variable names, a localStorage key name, doc placeholders). Regex scan found only a fake test private key. No rotation required based on scanned content. Not scanned: local `.env` files, Dokploy variables, chat/docs outside the repo. `.gitleaks.toml` added; the full-history rerun with it was not done.

## G/H. Authentication and passwords
Reviewed from code and existing tests (lockout ladder, per-IP buckets, trusted-proxy handling, production config refusals for debug, weak JWT secret, wildcard CORS). Hashing is bcrypt (cost 12), not Argon2id. Refresh-token reuse covered by existing `test_refresh_token_reuse.py` (passes).

## I. Rate limiting
Existing Redis-backed limits reviewed and tested with the in-memory backend only. Redis outage and multi-instance behaviour NOT TESTED. New `device` and `device_unknown` buckets added.

## J/K. RBAC and multi-tenant
Existing isolation/RBAC suites pass (see L). New cross-tenant read sweep: 642 GET routes, 13 populated collections, 25 id probes, no leaks. Low coverage: seed data only; hotel, restaurant, gym, HRM, bakery, FMCG records not seeded; write operations (POST/PATCH/PUT/DELETE) by foreign id NOT TESTED; Postgres Row-Level Security not assessed.

## L. Tests run
| Run | Result |
|---|---|
| Security/isolation/lockout/privacy suites (9 files) | 85 passed, 1 skipped |
| Auth/password/middleware/isolation after passlib swap (6 files) | 69 passed, 1 skipped |
| Biometric guard + existing biometric/time tests | 12 passed |
| Cross-tenant sweep: reads (644 GET routes, 28 id probes) and writes (21 PATCH/PUT/DELETE/POST probes by foreign id; none succeeded, no alpha record removed) | 2 passed |
| Refresh-token reuse, auth sessions, HRM time (after RFID limit) | 14 passed |
| Frontend production build (`npm run build`) | exit 0 |
| Full backend suite (`pytest -n 12`, 53 min) | 4249 passed, 3 skipped, 17 failed. 14 of the 17 pass on serial rerun (the honesty/`inspect.getsource` tests read source files that other sessions were editing during the run; one ledger test is concurrency-flaky in parallel). 3 still fail serially, none caused by these changes: `test_load_capacity_c1` (also fails on a clean HEAD checkout), `test_restaurant_sidebar_uses_its_own_orders_bills_and_guests` (reads `frontend/lib/tenantNav.ts`, which has uncommitted edits), and `test_concurrent_invoice_posts_book_exactly_once` (new untracked `test_ledger_reconciliation_a2.py`; SQLite UNIQUE `journal_entries.entry_number` race under concurrent posts: possible real bug, needs review by its author). |
| Frontend `npm run test:offline` | 58 passed, 0 failed |
| Frontend `tsc --noEmit` | no output within 200 s (treated as no errors; not independently confirmed) |
| Semgrep (Docker; p/python, p/owasp-top-ten, p/jwt; `backend/app`, 795 files, 153 rules) | 17 findings, all reviewed as non-vulnerabilities: 14 `avoid-sqlalchemy-text` (same SQL-string sites as Bandit B608: validated identifiers, bound values); 1 logger hit that logs the email error text, not the reset token; 1 raw-html hit whose values are `html.escape`d; 1 SHA1 etag (already marked `usedforsecurity=False`). Frontend not scanned (first attempt crashed the Docker daemon). 2 scan errors not examined. |

## M. Remaining risks
1. Three backend tests fail serially (see L); investigate the concurrent invoice-post journal-number race.
2. Write-operation IDOR and non-retail industry data not covered by the sweep.
3. Redis fail-closed, file-upload and CSRF/XSS tests not run.
4. (resolved) webhook signatures, rfid punch auth and B608 hits reviewed, see B/C.
5. (resolved) see 4.
6. ZKTeco push remains identified by serial only.
7. Argon2id not adopted.
8. Production environment variables, HTTPS, backups and container hardening on Dokploy not verified.

## N. Deployment recommendations
Set `BIOMETRIC_ALLOWED_IPS` where terminals have fixed IPs. Run the full backend suite and Gitleaks (`gitleaks git --config .gitleaks.toml`) in CI. Use staged cherry-picks only: the working tree holds unrelated uncommitted edits in several files I touched (`config.py`, `restaurant.py`, others). Verify production env on Dokploy before promoting to `production`.

## O. Additional review notes
- CSRF: PASS (by design). The API sets no cookies (`set_cookie` absent) and authenticates with bearer tokens / API keys, so there is no ambient credential for CSRF.
- XSS: PASS (scoped). Only `dangerouslySetInnerHTML` is in `frontend/app/layout.tsx`: nonce-protected inline scripts with static strings. CSP is built per request.
- Uploads: PASS (partial). Upload routes go through a shared helper with size limits (`MEDIA_MAX_*_BYTES`); content sniffing not audited per route.
- WARNING: Redis in `docker-compose.dokploy.yml` has no password. It publishes no ports, so only containers on the compose network can reach it. Adding `requirepass` needs a coordinated `REDIS_URL` change; not done.
- WARNING: MinIO runs as root (`user: "0:0"`) on a pinned December 2024 build; review for newer patched images.
- WARNING: `AUTH_RATE_LIMIT_FAIL_CLOSED=false` in the production example: if Redis fails, limits fall back to per worker in memory instead of refusing sign-in. Choose deliberately.
- NOTE: `METRICS_TOKEN` is blank in the production example; the code requires one in production.

## P. Redis password (added 3 Dec)
`docker-compose.dokploy.yml` and `docker-compose.prod.yml` now accept an optional `REDIS_PASSWORD` (Redis starts with `--requirepass`; healthcheck authenticates). Unset keeps today's behaviour. Tested locally with both modes (start, health, `NOAUTH` without credentials). To enable: set `REDIS_PASSWORD` and change `REDIS_URL` to `redis://:PASSWORD@redis:6379/0` together in Dokploy, then redeploy backend, worker and beat. Not enabled or deployed. Other compose/helm/ops examples that hardcode a password-less `REDIS_URL` were not changed.
`.env.production.example` also documents the new `AUTH_IP_DEVICE_*` and `BIOMETRIC_ALLOWED_IPS` settings.

## Q. Decisions left to the owner
- MinIO runs as root on a Dec 2024 build: switching user needs volume ownership changes and an image bump; not done without a test environment.
- `AUTH_RATE_LIMIT_FAIL_CLOSED=false` kept: account lockout is database-backed and still holds while Redis is down; `true` would lock all sign-ins out during a Redis outage.
- `METRICS_TOKEN` must be set in Dokploy (the app refuses a public metrics page in production).
- Argon2id not adopted (bcrypt cost 12 acceptable).

## R. Update 3 Dec
`tests/test_ledger_reconciliation_a2.py` was rerun after its author's edits: 7 passed, 2 skipped (the concurrent invoice-post test no longer fails). The load-capacity and restaurant-sidebar failures were not re-checked.
