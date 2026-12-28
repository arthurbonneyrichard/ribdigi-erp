# PHASE 6: Background sync (status)

Date: 2026-12-23. Branch `feature/ribdigi-windows-desktop`.

## Decision that differs from what I proposed (please read)
I asked whether the app could keep the user's **refresh token** on the PC so it could sync with nobody signed in. I did **not** build
that. The server (`POST /auth/refresh`) rotates the refresh token on every use and, if an already-rotated one is replayed more than
60 s later, **revokes every session of that user**. The web app and a second holder in the main process would collide sooner or later and
sign the user out everywhere. So the sync engine keeps **no refresh token**. The signed-in page hands it the current short-lived access
token (and the till operator token) over a validated bridge call every 15 s; they live in memory only and are withdrawn on sign-out.
Effect: sync runs whenever the app is open and signed in, on **any** page (not just the till) and after a restart. It does not run
before anyone has signed in since the app started; the sales wait safely in the local database. A device-bound sync credential (its own
server session or API key) would remove that limit, but needs a backend change and your decision; it is left for PHASE 8.

## What exists
- `desktop/electron/sync/engine.ts`: runs in the main process, reads `pending` sales for the signed-in person from the encrypted
  local database, oldest first, and sends each to `POST /pos/sales` (quotes to `/sales/quotations`) with the same body the web app sends
  (`client_request_id`, `offline_sync`, device and grant ids, no client total). The server stays the authority on prices and totals.
  It uses the app's own address (so it also works in remote mode) and the same launch secret as the windows.
- Outcomes mirror the web queue: confirmed (server returns a sale id) -> `synced`; no network / 5xx / 429 / 408 -> stays `pending`,
  persisted exponential backoff (2 s doubling, cap 1 h; survives restart); 401 -> stop, forget the token, no try counted; 423 (till
  locked) -> pause without touching the sale; other 4xx (price/stock conflict, bad data) -> `needs_attention` with the server's detail,
  kept whole and **not** retried automatically; 200 without a sale id is not trusted (`SYNC_UNCONFIRMED`, retry).
- Nothing is deleted. A sale left `syncing` by a crash goes back to `pending` on open and is re-sent with the same request id (server
  idempotency makes that harmless). One run at a time. Every try is a row in `sync_attempts`. Timer every 30 s plus a kick when the
  page reports it is online again or the token arrives.
- Store: `listToSend`, `updateOutcome` (never changes items/prices/totals; synced is final).
- Bridge: `syncSetAuth` (shape-checked token/ids, refused if sync is switched off), `syncStatus`, `syncKick`. Same trusted-sender rule.
- Web: `components/DesktopSyncBridge.tsx` (mounted in the dashboard layout; renders nothing in a browser), `adoptDesktopOutcomes` brings
  the browser queue in line with what the desktop already sent or flagged, so the page does not send the same sale again.
- Setting `syncEnabled` in `settings.json` (default on) switches the engine off for support or testing; sales then go out from the till
  page exactly as in a browser.

## Verified (2026-12-23, throw-away local API and test company, not production)
- `desktop`: 50 unit tests (14 new for the engine: body, order, other people's sales, no sign-in, till lock, backoff and later success,
  500/429, 409 conflict, 401, 423, operator token, unconfirmed 200, crash then re-send, overlapping runs, token never in the database
  or log, credential shape checks, settings).
- `frontend`: tsc clean; `test:offline` 103 pass (new: desktop outcome adopted, never goes backwards).
- Real app, packaged exe (twice) and dev build: `tests/e2e-sync.cjs` makes an offline cash sale in the till, kills the app, starts it as
  the full ERP (dashboard), and the engine sends the sale with the till page **never opened**; the server receives exactly one sale,
  the local record is `synced` with the server reference, status shows nothing pending, junk credentials are refused and withdrawing
  them stops the engine. `e2e-offline` (browser-side restore and send, engine off), store, login, POS and smoke tests also pass on the
  packaged exe; security fuses unchanged.

## Not done / not verified
- No sync with nobody signed in since app start (see above).
- Conflict **resolution** (manager approves/overrides) is still the web UI's job; the engine only flags and keeps the sale.
- Two things can send the same sale (engine and the till page). The server's idempotency makes a repeat harmless, and the page adopts
  the desktop's result, but a race in the same second is possible. The browser queue and desktop database remain two copies.
- Offline selling and sync were exercised with one cash sale. Not tested: card/MoMo, discounts, customers, many sales, a long outage,
  server restart mid-send, expired offline grant, quotes, sales made by a different cashier than the signed-in account (those wait for
  the till page by design).
- No user-visible sync status in the UI yet (status is available on the bridge; log lines in `logs/desktop.log`).
- Network detection is Electron's `net.isOnline()` plus request failures; no captive-portal handling.
- Electron `safeStorage` deprecation warnings remain (PHASE 8).
- Test API: another backend (not mine) took port 8000 earlier, so tests ran against my throw-away API on port 8001.
