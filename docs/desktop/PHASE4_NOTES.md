# PHASE 4: Dedicated POS window (status)

Date: 2026-12-23. Branch `feature/ribdigi-windows-desktop`.

## What exists
- The web POS already provides the till, touch layout, barcode wedge handling, till lock/passcodes, till-only sessions and a
  kiosk mode (`frontend/app/(dashboard)/pos`, `lib/posWedgeScan.ts`, `lib/posKiosk.ts`, `backend/app/pos_lock.py`). PHASE 4 reuses
  all of it and does not copy it.
- Desktop additions:
  - A separate **Point of Sale window** (`--pos`), next to the **ERP window** (`--erp`). Both share one sign-in and one local
    server. Menu: Window > Open ERP window (Ctrl+Shift+E), Open Point of Sale window (Ctrl+Shift+P), full screen (F11).
  - The last used window type is remembered in `settings.json` in the app data folder (flag > `RIBDIGI_MODE` > saved > ERP).
    A second launch with `--pos` or `--erp` opens or focuses that window in the running app.
  - **Till-only guard** (`security/posPaths.ts`): the POS window may show only `/`, `/pos`, `/sales` and their sub-paths. Full
    page loads, redirects and the web app's own in-page route changes that go elsewhere are sent back to `/pos`.
    The server's permissions still decide what a person may do; this only keeps the till window on till pages.
  - Menu bar hidden in the POS window (Alt shows it).

## Verified (2026-12-23, Windows 11, test company on a throw-away local API, not production)
- `desktop`: 17 unit tests pass (adds POS paths, settings file, start-mode order, secret gate).
- `tests/e2e-pos.cjs`, dev build and packaged exe: POS window signs in, ends on `/pos` although the web app heads for
  `/dashboard`; an in-page jump to `/inventory` and a full load of `/users` both return to `/pos`; a scanner-style burst of
  eight keys plus Enter produces a `products/search` request carrying the barcode. Passed.
- `tests/e2e-login.cjs` (ERP window): one-click sign-in, outside requests refused (403), session survives restart. Passed on both.
- Frontend `tsc --noEmit` clean; `test:offline` 99 pass.

## Not verified / not done
- **No sale was completed in the shell.** The scan test proves the search request, not that a product was added, a shift opened,
  a payment recorded or a receipt printed. Needs a seeded catalogue and shift (next to do, with printing in PHASE 7).
- Real USB scanner and touchscreen were not used; the scan is a synthetic key burst through the page's own wedge handler.
- Till lock (passcode) and till-only sessions were not exercised inside the shell. The guard allows `/sales` because
  till-only sessions are allowed there by the server; `/restaurant/till` (another desk's till) is deliberately not included.
- Kiosk mode (web feature) was not tested in the shell; a native kiosk window is not built.
- Offline selling in the shell was not exercised (PHASE 5/6).
- Only retail POS. Other industries' tills are unchanged and not given dedicated windows.
- No desktop shortcut for "POS" yet (installer, PHASE 10).
