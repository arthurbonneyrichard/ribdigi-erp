# PHASE 9: Automated and regression testing (status)

Date: 2026-12-24. Branch `feature/ribdigi-windows-desktop` (includes `production-darkmode-release`, merged locally).
How to run everything: `docs/desktop/TESTING.md`.

## Results (final run, on a freshly built and packaged app)
| Suite | Result |
|---|---|
| Backend `pytest -n 4` (SQLite) | **4531 passed, 16 skipped, 0 failed** (55 min; the 16 are Postgres-only tests that need `TEST_DATABASE_URL`) |
| Desktop unit tests | **83 passed** (was 50 at PHASE 5; coverage of `electron/**` 93.6% lines, 86% branches before the last additions) |
| Frontend `test:offline` (what CI runs) | **105 passed** |
| Frontend `test:lib` (new) | **81 passed**, in 13 files CI never ran |
| Type checks (desktop, frontend) | clean |
| Real app, packaged exe: smoke, store, login, POS, offline, sync, hardware, hardening, egress | **all pass** |
| Security fuses on the packaged exe | unchanged |

No existing test was removed, skipped or loosened. Backend code was not touched by this work.

## Regression coverage for every bug found in earlier phases
Each of these has a test that fails without the fix: DB key written before the OS master key was durable (storage, e2e-store);
old identifiers left in free pages after migration (storage); a failed-open DB handle locked on Windows (storage); top-level secrets
leaking into `extra` (storage); refresh-token replay risk (no refresh token stored, sync tests); sync racing the browser-queue wipe
(`syncEnabled`, e2e-offline); blocking "ERR_ABORTED" box freezing the app (e2e); report lost on a kill and double printing (hardware
tests); debug port on released builds, LAN probing from pages, secrets in logs (security tests, e2e-hardening, e2e-egress).

## Found and fixed in this phase
1. **Sync timers could raise an unhandled promise rejection** in the main process if the local database was closed or errored during a
   timer-driven run, and `status()` threw on a closed database. Both now log and carry on (new test).
2. **13 frontend test files (81 tests) were never run by CI** (`test:offline` lists 21 of the 34 files; the 13 use `import.meta` or
   extensionless imports the compile step cannot handle). They all pass. Added `npm run test:lib` (runs them with Node's built-in
   TypeScript support and a small resolver hook). **CI is not changed**: add `npm run test:lib` to the `web-tests` job when you want it.
3. New unit tests: agent poll loop start/stop/backoff, sync timer start/stop, grant and resolution fields in the sync body, log
   rotation, closed-database handling.

## Honest limits
- The end-to-end suites run against a **throw-away local API with one company and simulated devices**; they do not exercise your
  production data, a real printer, drawer, scanner, touchscreen, Mobile Money/card terminal, 2FA/passkey sign-in or the till passcode
  inside the app.
- Not run: the Postgres-only backend tests (16), backend load tests, Windows 10, an installed (setup .exe) build, upgrade/uninstall.
  Those belong to PHASE 10.
- The e2e suite drives the app with timing waits; occasional single failures under heavy machine load happened once
  (till button not found) and passed on rerun. Run it on an idle PC.
- `main.ts` (window wiring) has no unit coverage; it is covered only by the e2e runs.
- No CI job runs the desktop tests yet (needs a Windows runner); they run by hand with `npm run verify`.
