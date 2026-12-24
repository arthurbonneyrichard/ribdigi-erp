# Testing the Windows desktop app

Everything below runs on a Windows PC with Node 24. Nothing here touches production: the end-to-end tests use a **throw-away
local API** (SQLite file, one test company) and **simulated devices**. No real printer, cash drawer or payment is ever used.

## 1. Fast checks (about 1 minute)
| What | Command (folder) | Covers |
|---|---|---|
| Desktop unit tests (83) | `npm test` (desktop) | security rules, local server, POS paths, encrypted store, sync engine, printing, agent |
| Desktop type check | `npx tsc --noEmit -p tsconfig.json` (desktop) | |
| Frontend type check | `npx tsc --noEmit -p tsconfig.json` (frontend) | |
| Frontend offline suites (105) | `npm run test:offline` (frontend) | till offline queue, receipts, errors, CSP... (this is what CI runs) |
| Frontend other lib suites (81) | `npm run test:lib` (frontend) | 13 files CI does not run: API, billing, nav, reports, restaurant offline... |

## 2. Real-app end-to-end (about 10 minutes, needs the throw-away API)
`npm run verify` (desktop) = unit tests + `npm run e2e`. The e2e scripts launch the real Electron app (dev build, or the
packaged exe when `E2E_EXE` is set) and drive it over the DevTools protocol:
`e2e-login` sign-in, `e2e-pos` till window and scanner burst, `e2e-store` encrypted offline database, `e2e-offline` selling with the
server unreachable and restoring after browser data is wiped, `e2e-sync` background sync, `e2e-hardware` printing/drawer/pairing against
a simulated printer, `e2e-hardening` released app refuses a debugging port, `e2e-egress` pages cannot reach local/LAN addresses.
`node tests/smoke.cjs` checks the bridge, isolation and no Node in the page.
Set `E2E_API`, `E2E_COMPANY`, `E2E_EMAIL`, `E2E_PASSWORD` for a **throw-away** company only.

Setting up the throw-away API (not part of the repo): from `backend`, run a local uvicorn on port 8001 against a fresh SQLite file,
seed one company, one store, one product with stock; build the web app with `DESKTOP_API_URL=http://127.0.0.1:8001/api/v1 npm run stage-web`.

## 3. Packaged app
`npx electron-builder --win --dir` (set `CSC_IDENTITY_AUTO_DISCOVERY=false` when there is no certificate), then run section 2 with
`E2E_EXE` and `SMOKE_EXE` pointing at `release/win-unpacked/Ribdigi ERP Desktop.exe`. The tests add the marker file
`resources/allow-e2e-debug` for their own run and remove it afterwards; a release must not contain it.

## 4. Backend
`cd backend && PYTHONPATH=. python -m pytest -q -n 4` (SQLite; the Postgres-only tests are skipped unless `TEST_DATABASE_URL` points
at a throw-away database). Never point it at a production database.

## What a failing test means
- A security test failing is a release blocker, never a test to relax.
- An e2e timing failure (button not found, page not ready): rerun once; if it passes 3 of 3 it was timing. Note it.

## Release checks (PHASE 10)

- npm run release builds the installer; npm run verify-release -- <win-unpacked folder> [api url] re-checks a build. See RELEASE.md.
- tests/updates.test.ts covers the update service (included in npm test).
- Install, upgrade and uninstall were done by hand on Windows 11 (see PHASE10_NOTES.md). They are not automated.
