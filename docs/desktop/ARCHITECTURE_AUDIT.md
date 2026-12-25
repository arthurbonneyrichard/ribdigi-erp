# Ribdigi ERP Desktop: PHASE 1 architecture audit

Date: 2026-12-23. Branch: `feature/ribdigi-windows-desktop` (from `main` at `74bef34de7`).
Scope: read-only audit. No application code was changed in this phase.

How to read this: every statement below was checked in the repository on this date unless it is marked
**Not verified**. Where the brief assumed something exists and it does not, that is called out.

## 0. Headline findings

1. **The frontend cannot be a static Electron bundle.** It is a Next.js 16 app with `output: 'standalone'`, a
   per-request CSP nonce in `frontend/proxy.ts`, and `/api/v1/*` rewrites to the backend in `next.config.mjs`.
   The browser always calls the relative path `/api/v1` (`apiRoot()` in `lib/api.ts`). Electron must therefore either
   (a) load the hosted ERP over HTTPS, or (b) run the Next standalone server locally. This is the main design decision (section 3).
2. **A large offline POS engine already exists, in the browser.** `lib/posOffline.ts` (1,409 lines): encrypted IndexedDB
   queue, server-issued device-bound grants, stock allocation, backoff, conflict states, and an outside copy through the
   till print agent. The brief's "do not rely on localStorage or sessionStorage" is already met; the gap is that
   IndexedDB is not durable and sync only runs while the POS page is open (section 6).
3. **Server-side idempotency and conflict handling already exist** (`transactions (tenant_id, client_request_id)`,
   `CLIENT_REQUEST_REUSED`, `PRICE_CONFLICT`, `STOCK_CONFLICT`, `offline_sync_events`). The desktop should reuse
   `POST /pos/sales` and not add a second sync API.
4. **There is no real device registration or licensing.** `pos_devices` is a heartbeat table. `device_id` is a random
   value from IndexedDB. There is no activation, revocation of a device from cloud access, or subscription device limit.
   Revoking only blocks offline selling (`offline_blocked`, `OfflineGrant.revoked_at`). Section 9.
5. **Printing already has a silent path** (`print-agent` + `receipt_print.py` job queue), but it needs a separate Python
   process on the till. The brief wants Electron to print silently on its own. The server-side job model can be reused.
6. **No Electron, desktop, NSIS or code-signing assets exist** in the repo. Greenfield.
7. **Environment caveat found during this audit:** the original `ribdigi-erp` folder under OneDrive is a damaged git
   checkout (about 2,400 tracked files missing, unreadable history). This audit was done in `ribdigi-erp-fixed`, a clean clone
   of `ribdigi-erp-recovered`. Two uncommitted CSS edits in the damaged folder were not carried over.

## 1. Repository layout (verified)

| Area | Location | Notes |
| --- | --- | --- |
| Backend | `backend/app` (350 modules), `backend/tests` (1,140 files), Alembic in `backend/alembic` | FastAPI, async SQLAlchemy, Celery |
| Frontend | `frontend/` | Next 16.4.6, React 19.2.9, TypeScript 5.9; deps are only `next`, `react`, `react-dom`, `leaflet` |
| Ops | `ops/` (print agent, industry impact, prometheus, k8s smoke) | |
| Deploy | `docker-compose*.yml`, `helm/`, `k8s/` | Dokploy deploys the `production` branch |
| Docs | `docs/` (many audits, `OFFLINE_POS.md`, `PRINTER_SETUP.md`, `POS_LOCK_AND_DIGITAL_MENU.md`) | `docs/desktop/` is new |
| CI | `.github/workflows/ci.yml` | Python 3.11 pytest, Node 20 build, `npm run test:offline`, per-industry matrix, Postgres lockout tests |

Local toolchain on this machine: Node 24.19, Python 3.12. CI uses Node 20. Electron work must pin a Node/Electron pair and not assume either.

## 2. Existing components and reuse

### Reusable as-is
- **Whole ERP UI** under `frontend/app/(dashboard)/` (accounting, ai, audit, backup, bakery, billing, company, credit, crm,
  customers, dashboard, departments, ecommerce, expenses, fmcg, gift-cards, gym, hospital, hotel, hrm, integrations,
  inventory, jobs, notifications, platform, pos, prescriptions, printers, purchasing, reports, restaurant, sales, security,
  stores, support, tax, users). Industries are driven by `lib/industries.ts`, `industryModules.ts`, `tenantNav.ts`.
- **Auth**: `/auth/login` (admin, with `portal:"admin"`), `/auth/staff-login` (username, no company code), `/auth/refresh`,
  `/auth/logout`, `/auth/sessions`, `/auth/full-sign-in`, 2FA/passkeys. Lockout and per-IP limits in `auth_guard.py`.
- **POS server API**: `POST /pos/sales`, `/pos/offline/authorize|status|catalog|release|conflicts`, `/pos/offline-policy`,
  `/pos/devices/heartbeat`, `/pos/lock/*`, `/pos/sales/{id}/returns`, `/pos/products/search`, `/pos/momo`.
- **Receipts**: `app/receipt_print.py` builds receipts from committed payments; `POST /printers/receipts`; job queue
  `printers/jobs`; `print_agents` pairing; per-till printer settings in `tenants.print_branding["pos_terminals"]`.
- **Idempotency**: `app/idempotency.py` (`Idempotency-Key`) plus POS `client_request_id`.
- **Barcode wedge**: `lib/posWedgeScan.ts` already handles HID keyboard scanners (50 ms gap, Enter terminator). No driver work needed.
- **Offline engine** in `lib/posOffline.ts`, `posOfflineJournal.ts`, `deviceCrypto.ts`, `authStorage.ts`, `connectivity.ts`.
- **Other desks' offline** (each has its own queue and sync route): restaurant (`restaurantOffline.ts`, `/restaurant/till/offline/sync`),
  bakery (`/bakery/till/offline/sync`), FMCG (`fmcgOffline.ts`).

### Needs modification
- `lib/connectivity.ts` / `posOffline.ts`: add a desktop transport (IPC to the main process) behind the existing interface, keeping the web path unchanged.
- `lib/receiptPrint.ts`, `posReceiptPrint.ts`: add a desktop silent-print branch. Today the web path is the job overlay or a hidden iframe.
- `lib/posDrawerBridge.ts` and the drawer settings (`StoreDrawerSettingsUpdate`, modes none/mock/network/browser_bridge): add a desktop drawer mode.
- `frontend/proxy.ts` / `lib/csp.ts`: CSP `connect-src` allows only `'self' https: wss: http://127.0.0.1:8765`. Any custom desktop protocol or local server origin must be added deliberately.
- `public/sw.js`: service worker behaviour inside Electron must be decided (it returns before caching `/api/`).
- `app/manifest.ts` PWA assets exist; they are not a Windows icon set.

### Missing (new work)
Electron main/preload, SQLite store, desktop sync engine, Windows silent printing and ESC/POS drawer pulse, device
registration/licensing API, update service, installer, signing, icons, splash, desktop test harness.

## 3. Key design decision: how the renderer loads the ERP

| Option | How | Pros | Cons |
| --- | --- | --- | --- |
| A. Remote shell | Electron `BrowserWindow` loads the hosted ERP URL over HTTPS | Always current; one frontend; no local server | Needs network to start; ERP code runs from a remote origin, so preload exposure must be tightly allowlisted; offline start impossible unless cached |
| B. Bundled standalone server | Ship `.next/standalone` and start it on `127.0.0.1` with the main process | Starts offline; `/api/v1` rewrite and CSP keep working unchanged | Large installer, Node runtime to ship and patch, a local HTTP port to secure, version skew with backend |
| C. Static export | | Not possible without removing proxy.ts nonce CSP, rewrites and server routes | Rejected |

**Recommendation for approval:** option B for the POS (must start with no internet), with option A allowed for the full ERP when online.
This is a proposal, not a decision. It affects installer size and the update model, so it needs your sign-off before PHASE 2.

## 4. Authentication and tenancy (verified)

- Tokens: access and refresh live in memory plus encrypted IndexedDB (`ribdigi-session-auth`); never `localStorage`
  (`authStorage.ts`). Tenant UUID is kept for `X-Tenant-ID` (header is UUID-validated server-side; a mismatch with the JWT is 403).
- The AES-GCM key is non-extractable in IndexedDB (`deviceCrypto.ts`). It protects data at rest from casual reading, not from XSS or a user with profile access.
- Two sign-ins: Admin (company code + email) and User (username/email, no company code). Locked accounts, IP limits (30/min login, 5/min failed) return 401/429.
- Till lock: `X-Pos-Operator` token, `423 POS_LOCKED`, till-only sessions (`403 TILL_ONLY`) restricted to an allow-list. A new desktop API used by the till must be added to `pos_lock.till_only_path_allowed`.
- Tenant isolation: shared schema with `tenant_id` (`ADR_001_TENANCY.md`) plus per-desk databases (`DeskRoutingMiddleware`). Store scope through `UserStoreMembership`.
- CORS: `CORS_ORIGINS` env, production forbids `*`, `allow_credentials: true`, header allow-list includes `Idempotency-Key` and `X-Tenant-ID`. Browser calls are same-origin through the Next rewrite, so CORS has not mattered so far. A custom Electron origin (`app://`, `file://`) would hit it and must be added to the allow-list, or option B avoids it.

## 5. POS implementation (verified)

- Page: `frontend/app/(dashboard)/pos/`. Retail desk. Restaurant (`/restaurant/till`), bakery (`/bakery`), gym and hotel have their own tills; they are **not** the retail POS.
- Tenders: cash, card, wallet, credit, other, split. Card and Mobile Money are *recorded*, not collected (`OFFLINE_POS.md`). Real MoMo prompts go through `till_payments.py` (Paystack, per-company key) via `/pos/momo`.
- Offline-allowed tenders: cash, card, Mobile Money, bank transfer (recorded). Wallet, gift card, loyalty online only. Credit only with the `credit_sale` grant action.
- Returns: `POST /pos/sales/{id}/returns`; held sales and layaway in `pos_extras`; serial tracking.
- Server recomputes prices, tax, stock; client totals are not trusted (`PRICE_CONFLICT`, `STOCK_CONFLICT`). This already satisfies the brief's rule about client-submitted totals for POS sales.
- Industry list in code: retail, wholesale, pharmacy (on the retail desk), restaurant, bakery, FMCG, gym, hotel, HRM, hospital. The brief's list matches except it omits hospital and HRM-as-desk; pharmacy and wholesale share the retail desk.

## 6. Offline and synchronisation (verified, with gaps)

What exists:
- IndexedDB `ribdigi-pos-offline` (v3), encrypted payloads, scoped by tenant/user/store; states `pending|syncing|synced|needs_attention|dismissed`; backoff capped at 1 h; synced rows kept 30 days.
- Server grant `POST /pos/offline/authorize` (device-bound, `offline_valid_until`, default 168 h, tenant override 1–168 h), per-device stock allocation, `release`, conflicts list and resolution, `OfflineSyncEvent` audit.
- Duplicate protection: unique `(tenant_id, client_request_id)`; same id with different content → 409 `CLIENT_REQUEST_REUSED`.
- Outside copy: print agent writes `%LOCALAPPDATA%\Ribdigi\pos-offline-journal.json` on the till.
- Tests: `npm run test:offline` (21 tests per docs, using fake-indexeddb), backend `test_offline_pos_*`, `test_pos_offline_journal_r1.py`.

Gaps against the brief (all stated by the project's own docs as well):
1. **Not durable.** IndexedDB is lost when site data is cleared or in a private window. SQLite in the main process fixes this.
2. **Sync runs only while the POS page is open and signed in.** The brief requires a background engine that survives window close. Needs a main-process engine.
3. **Device id is a random IndexedDB value**, not hardware-bound; the project docs say so.
4. **Refresh token needed to sync in the background.** Today syncing needs a live online sign-in. A background engine needs protected token storage (Credential Manager / DPAPI via Electron `safeStorage`) and a clear rule for what happens when the refresh token expires or the account is locked.
5. **Only the retail POS and (separately) restaurant/bakery/FMCG have queues.** The brief says "POS". Scope for restaurant, bakery and FMCG tills must be agreed, or they stay as they are.
6. **Server never marks a "stale price" window.** The brief wants configurable offline restrictions (stale prices, discount limits, stock limits). Stock limits exist (allocation); price staleness and offline discount caps are **not verified** server-side and probably need a policy field.
7. **No `Idempotency-Key` on `POST /pos/sales`**; it uses `client_request_id`, which is equivalent for the desktop and need not change.

## 7. Receipt printing, drawer, scanner

- Receipts: `receipt_print.py` builds from the committed payment, jobs are idempotent, statuses are honest (a job is `printed` only when the printer or Windows queue accepted the bytes).
- Connection types: `browser_dialog`, `print_agent`, `network` (allow-listed LAN, refused for private addresses in production unless `LAN_DEVICE_ALLOWLIST`).
- Print agent (`ops/print-agent`, Python stdlib): `windows:`, `tcp:host:9100`, `serial:COMn`, `file:`; pairing by code; local HTTP on `127.0.0.1:8765` for the journal and drawer.
- Drawer: store drawer settings (`none|mock|network|browser_bridge`), `POST /pos/sessions/{id}/drawer/open` with a required reason; auto-open on cash sale.
- Gap: Electron can print silently with `webContents.print({ silent: true, deviceName })`, but that prints HTML on Windows drivers and is poor for 58/80 mm thermal paper. Reliable thermal output and drawer pulse need raw ESC/POS bytes to the spooler or a TCP/serial port. Reusing the agent's printing code as a Node module (or spawning the existing agent) are the two options to decide in PHASE 7.
- Printer discovery: Electron `webContents.getPrintersAsync()` lists installed Windows printers; USB direct and network discovery are **not verified** and should not be promised.
- Scanner: HID wedge handled in the web code already.

## 8. Security considerations

Existing strengths: nonce CSP (modes legacy/report-only/enforce; production default is still `legacy`, which allows `'unsafe-inline'` scripts), HSTS, `X-Frame-Options: DENY`, no Next advertising, rate limits, audit chain, locked-down till-only sessions.

Desktop-specific risks to design for:
- Renderer loading remote content with a preload bridge: expose only narrow, validated IPC; verify `event.senderFrame.url` origin on every handler.
- `webPreferences`: `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`. A preload must not need Node APIs under sandbox, so the IPC surface is `contextBridge` only.
- Navigation: block `will-navigate`, `setWindowOpenHandler` deny, allow-list the API/ERP hosts; HTTPS only except `127.0.0.1` for option B.
- Local SQLite holds sale data and cached customers. Encrypt the sensitive columns or the file (SQLCipher is an added native dependency; app-level AES-GCM with a key sealed by `safeStorage` is lighter). Decision needed. The server stays the authority; locally cached permissions only gate the UI.
- Token storage: `safeStorage` (DPAPI) is acceptable. "Windows Credential Manager" would need `keytar`/native code; DPAPI via `safeStorage` is the simpler equivalent.
- The Electron renderer must never reach PostgreSQL, Redis or RabbitMQ; none of the existing client code does.
- Auto-update trust: needs a signed channel; see section 10.
- XSS in the web app still reads in-memory tokens (documented in `OFFLINE_POS.md`). The desktop does not fix that by itself.

## 9. Device registration and licensing (verified: mostly missing)

Present:
- `pos_devices` (tenant, `device_id`, label, store, user, `app_version`, `user_agent`, queue count, `offline_blocked`, `last_seen_at`) with `POST /pos/devices/heartbeat` and `GET /pos/devices`.
- `OfflineGrant` revocation (`POST /pos/offline/devices/{device_id}/block`) blocks *new offline sales*.
- Package gating by `entitlements.py` / `features.py`; package store limits (`max_stores`, `store_entitlements`).

Missing, to be built (and none of it exists today):
- Activation and per-device secret/token (a device must prove identity; today any client can send any `device_id`).
- Device limit per subscription package. **There is no device-count field in `packages.py` or `entitlements.py`.** The brief says to extend existing licensing; this requires a new package field, a registry entry in `app/features.py` and a migration, and a product decision on limits per Bronze/Silver/Gold.
- Cloud-wide revocation: a revoked device must be refused by `current_claims` for sync and API use, not only for offline selling.
- Offline grace period policy tied to device state (the existing 1–168 h grant is the natural base).
- Desktop app version enforcement ("minimum supported version").

## 10. Updates, build and release

- No Electron, electron-builder, NSIS config, icons, or signing assets exist. The repo has no `desktop/` folder.
- Auto-update needs a publishing location for update metadata and installers (GitHub Releases, Dokploy-served files, or object storage) and a **code-signing certificate**. **Not verified:** whether you have a certificate. Without one the installer is unsigned and Windows SmartScreen will warn; the docs must say so. Electron's updater verifies signatures only on signed builds on Windows.
- Windows 10/11 end-to-end tests need a Windows runner. Current CI is Linux only. A Windows CI job (or a documented manual test matrix) is required for acceptance criteria 2, 7, 8 and 14.
- Native modules (SQLite) must be rebuilt for Electron's ABI: `better-sqlite3` with `electron-rebuild`, or Node's built-in `node:sqlite` (available in Electron versions that bundle a recent Node). **Not verified** which Electron version will be chosen; decide in PHASE 2.

## 11. Missing or changed backend APIs (proposed, not yet built)

All new endpoints need auth, tenant validation, permission check, validation, rate limit and audit, per the brief.

| Capability | Existing | Proposal |
| --- | --- | --- |
| Device register / activate | none (heartbeat only) | `POST /desktop/devices/register`, `GET /desktop/devices`, `POST /desktop/devices/{id}/revoke` |
| Heartbeat + version | `POST /pos/devices/heartbeat` | Extend, or reuse and add `platform`/`channel` fields |
| Offline sale submit | `POST /pos/sales` + `client_request_id` | Reuse unchanged |
| Ack / status | `POST /pos/offline/status` | Reuse |
| Cached data | `GET /pos/offline/catalog`, `/pos/products/search` | Reuse; add price version/`as_of` for staleness rules |
| Version check / update feed | none | `GET /desktop/updates/check?version&channel` (or a static signed feed outside the API) |
| Device limits | none | New package feature + migration |

Rule for migrations: any new migration must follow the linear chain (`DBA_STAMP_20260928_LINEAR.md`) and be tested on Postgres, since SQLite tests cannot show races (AGENTS.md).

## 12. Test and build baseline

- Backend: `cd backend && PYTHONPATH=. pytest -q` (1,140 test files; the full suite is long and some tests need Postgres/Redis).
- Frontend: `npm run build`, `npm run test:offline` (custom node harness with `fake-indexeddb`). There is no Jest/Vitest/Playwright; `lib/*.test.ts` files run through that harness.
- **Not run in this phase.** The baseline suites were not executed during the audit, so pass/fail status of `main` is unknown to me. PHASE 2 should record a baseline before any change.
- No existing Electron, Windows or hardware tests.

## 13. Unresolved decisions (need your answer)

1. Renderer model: option B (bundled local server) for POS plus remote shell for the ERP, or remote shell only?
2. Local SQLite: `better-sqlite3` + app-level encryption, or SQLCipher? Which Electron/Node version?
3. Scope of offline: retail POS only, or also restaurant/bakery/FMCG tills?
4. Device limits per package (Bronze/Silver/Gold)? Where do updates and installers get published?
5. Do you hold a Windows code-signing certificate?
6. Printing: reuse the Python agent, or port its ESC/POS code to Node inside Electron?
7. Hardware for testing: which receipt printer and scanner models are available?
8. The two uncommitted CSS edits from the damaged folder, and the folder swap, are still open.

## 14. Proposed files for PHASE 2 (Electron foundation and Windows dev build)

New (nothing existing modified except where noted):
- `desktop/package.json`, `desktop/tsconfig.json`, `desktop/electron-builder.yml`, `desktop/.gitignore`
- `desktop/electron/main/main.ts` (app lifecycle, single instance, window creation)
- `desktop/electron/main/window.ts` (secure `BrowserWindow` options, navigation and permission guards)
- `desktop/electron/main/csp.ts` (session header handling for the local origin)
- `desktop/electron/preload/preload.ts` (`contextBridge`, versioned empty API: `getAppInfo` only)
- `desktop/electron/security/ipcGuard.ts` (sender-origin check, channel allow-list)
- `desktop/electron/security/navigation.ts`
- `desktop/electron/services/config.ts` (environment, server URL, HTTPS-only rule)
- `desktop/resources/icon.ico` (placeholder generated from the existing brand mark, to be replaced), `desktop/resources/splash.html`
- `desktop/tests/security.test.ts` (window options, IPC allow-list, navigation guard)
- `docs/desktop/PHASE2_NOTES.md`
- Root `.gitignore` additions for `desktop/dist`, `desktop/out`, `desktop/node_modules`

Possibly modified (only if option B is approved): `frontend/scripts/prepare-standalone.js` (document the standalone output location), nothing else in the web app.

Not in PHASE 2: SQLite, sync, printing, device registration, updates, installer signing. Those are phases 5–10.

## 15. Phase 1 acceptance

- Audit written from the actual repository: yes.
- Items **not verified** are marked above (baseline test results, certificate, hardware, Electron/SQLite versions, printer discovery over USB/network).
- No implementation started. Awaiting approval and answers to section 13.
