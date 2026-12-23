# PHASE 5: Local SQLite store for offline sales (status)

Date: 2026-12-23. Branch `feature/ribdigi-windows-desktop`.

## Decision (mine, please confirm or overrule)
The web POS already has a working offline queue (encrypted IndexedDB) and already mirrors every save and state change to an
"outside copy" and restores from it when site data is cleared (`frontend/lib/posOfflineJournal.ts`, previously only the Python till
agent). PHASE 5 plugs the desktop's SQLite database in behind that same hook. It is **a durable copy next to the web queue, not a
second queue and not a replacement**. The web queue still decides what to send; nothing was changed in how sales are priced,
queued or sent. PHASE 6 moves the sending into the main process and will read from this database.

## What exists
- `desktop/electron/storage/`: `database.ts` (SQLite, WAL, `synchronous=FULL`, migrations by `user_version`), `crypto.ts`
  (AES-256-GCM per row), `keystore.ts` (key sealed by Windows DPAPI via Electron `safeStorage`), `validate.ts` (shape, size, secret removal).
- Engine: Node's built-in `node:sqlite` (SQLite 3.54 in Electron 45): no native module to rebuild or ship. **Its Node API is still
  marked experimental in Node 24**; if that changes, the store is one file to adapt (`better-sqlite3` is the fallback).
- Tables: `offline_sales`, `sync_attempts`, `conflicts`, `audit_events`, `meta`. Sale lines live inside the encrypted record, so there is
  no separate items table. `sync_attempts` and `conflicts` are created now and used by PHASE 6.
- Rules enforced in code and tests: no way to delete an unsynced sale (only synced rows older than 30 days are purged); a saved sale's
  items, prices and totals never change (a mismatch is refused and audited); `synced` is final; sales found `syncing` after a crash go
  back to `pending`; a wrong key refuses to open instead of starting over; a damaged file is moved aside (never deleted) and the newest
  healthy backup restored; backups (`VACUUM INTO`) at start, every 6 h and on quit, newest 7 kept; a clean close checkpoints the WAL.
- Bridge (frozen, validated again in the main process): `journalPut(record)`, `journalList(tenantId, userId)`; both refuse any sender
  that is not the top frame of the app's own origin. The web code uses it automatically inside the desktop shell; otherwise it
  behaves exactly as before.
- Log file `logs/desktop.log` in the app data folder for support (no sale contents, tokens or passwords).

## Found and fixed during this phase
1. **Key durability trap.** Windows `safeStorage` keeps its master key in the profile's `Local State`, which Chromium writes about
   10 s after first use. Killing the app inside that window left a sealed key nobody could open (seen in a real test: after the kill the
   store was unavailable). A new database key is now written only after `Local State` holds the master key; until then the store reports
   "unavailable" (about 2-10 s on first start only) and the browser queue carries on.
2. Top-level secret fields (for example `access_token`) were kept in the stored extras; now dropped. A failed open of a damaged file
   left it locked on Windows; the handle is now closed before the file is moved.

## Verified (2026-12-23, Windows 11, throw-away local API and test company, not production)
- `desktop`: 35 unit tests pass (31 at first, plus hashed identifiers, v1 upgrade, wrong-key upgrade and the catalogue copy), including a real hard kill of a process right after a save, a corrupted file with and without a
  backup, a wrong key, backup rotation, key sealing and the durability gate.
- `frontend`: `tsc` clean; `test:offline` 102 pass (two more tests for the catalogue copy and the late copy of sales; earlier new test: inside the desktop app a queued sale reaches the desktop database, site
  data is cleared, and the sale is restored with the same `client_request_id` and totals).
- Real app, `tests/e2e-store.cjs` (dev build 3x, packaged exe 3x): save through the bridge, a changed sale is refused, junk is refused,
  other users see nothing, the app is killed hard and relaunched, the sale is still there with its state and totals, item names are not
  readable in the database file, the key file is in Electron's sealed format, a backup exists. Passed.
- Packaged exe: smoke, login and POS tests still pass; security switches unchanged.

## Follow-up fixes (same day, requested before PHASE 6)
1. **Sales saved before the store opened** are now copied in once it is open (`copyQueueToDesktopWhenReady`, retries for about a minute,
   safe to repeat). Unit test covers it.
2. **Catalogue copy.** Products, prices and customers the POS caches for offline selling are also kept in the local database
   (encrypted, size-limited, removed on sign-out) and restored into the browser cache when site data was cleared. The web app's copy is
   still the working one.
3. **Identifier columns are no longer readable.** Company, user, store, device, server sale id and server receipt number are inside the
   encrypted record; company and user are looked up through keyed hashes, and the payload fingerprint is keyed too. A version 1
   database is converted in place (inside one transaction; wrong key refuses; deleted pages are overwritten and the file compacted).
   Verified by test and by searching the real database and its log file for the ids.
4. **Offline selling exercised end to end in the real app** (`tests/e2e-offline.cjs`, dev build and packaged exe): refresh offline
   selling, go offline, add the product, take cash (receipt `OFF-...` "PENDING SYNC"), the sale is in the local database, the app is
   killed and restarted, all browser data is wiped, the sale is restored from the local database, sent to the server exactly once
   and marked synced.
5. The main process now writes the reason (never contents) when the local database refuses a sale.

Test API note: another backend (from the `ribdigi-erp-recovered` folder, not mine) started on port 8000 during testing, so the
final runs used my throw-away API on port 8001 with the staged web app rebuilt against it.

## Still open
- No background sync yet (PHASE 6): sending still happens from the POS page. Nothing reads `listUnsynced`, `sync_attempts` or `conflicts`.
- Electron 45 prints deprecation warnings for `safeStorage.isEncryptionAvailable/encryptString/decryptString`; they work today but the
  async versions (`isAsyncEncryptionAvailable`, `encryptStringAsync`, `decryptStringAsync`) should replace them (PHASE 8).
- Two copies of the queue exist (browser queue = working copy, desktop database = durable copy) until PHASE 6 moves sending into the
  main process.
- If the user deletes the app profile, the OS master key is gone and the database cannot be read; the files are kept, not erased.
- Remaining readable columns: state, retry count, created/updated/synced times. Backups carry the same split.
- No settings screen or user-visible store status yet (only a warning dialog on problems and `logs/desktop.log`).
- `node:sqlite` performance with large queues was not measured. Offline selling was exercised with one sale and one cash payment,
  not with card/MoMo, discounts, customers, held sales or returns.
- A real scanner, receipt printer, cash drawer and a Windows 10 machine were not available; none of PHASE 5 depends on them.
- Test harness: back-to-back launches need the previous instance to finish shutting down; the scripts wait for the port.
