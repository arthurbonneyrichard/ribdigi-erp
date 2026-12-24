# PHASE 7: Hardware and printing (status)

Date: 2026-12-23. Branch `feature/ribdigi-windows-desktop`.

## What exists
- The app now does what the separate Python till agent (`ops/print-agent`) did, so a till needs no Python install. The Python agent is
  left untouched and still works for browser tills.
- `desktop/electron/hardware/`:
  - `escpos.ts`: receipt text -> bytes (init, code page 437, feed, full cut). Control characters are dropped, so page text can never carry
    printer commands (a test tries to smuggle the drawer kick and a cut through a receipt). Fixed drawer pulse `ESC p 0 25 250` (same
    bytes the server uses).
  - `transport.ts`: `tcp:HOST[:PORT]` (LAN printer, private addresses only, ESC/POS real-time status: out of paper / offline are refused
    before anything is sent) and `windows:<printer name>` (raw bytes through the Windows print queue via a small PowerShell/winspool
    call, checks the printer exists and is not offline). Nothing opens a print dialog.
  - `service.ts`: settings (sealed agent token, receipt printer, drawer target, printed-reference list), pairing with the ERP, the print
    agent loop (claims this till's jobs with its own `X-Print-Agent-Token`, prints each once with copies, reports `printed` only after the
    printer accepted the bytes, keeps an unsent report and never reprints the job), local printing of offline receipts (each reference
    prints once unless "again"), drawer kick (500 ms guard), test slip.
- What the **web page** may do (validated bridge, trusted sender only): `printLocal(ref, text, again)`, `drawerKick()`,
  `hardwareStatus()` (booleans only). It cannot choose a printer, pair the till, or send bytes.
- What only the native **Hardware settings** window may do (menu Window -> Hardware settings, Ctrl+Shift+H, or `--hardware`): choose
  receipt printer and drawer (installed Windows printers are listed), save, print a test slip, open the drawer, pair/unpair. It has its
  own preload and is not reachable from any ERP page.
- Web changes: offline receipts (`sendToTillAgent`) and the drawer kick (`dispatchDrawerKick`) use the desktop bridge when present;
  in a browser nothing changes. Online receipts need no web change: the server queues the job and the app's agent collects it.
- Barcode scanners: keyboard-wedge scanners already work through the web till (proven in PHASE 4, a scan burst becomes a barcode
  search). Nothing extra was needed in the shell.
- Also fixed (found while testing, not hardware related): a blocking "ERR_ABORTED" error box could freeze the whole app when a
  navigation was superseded (for example a redirect). ERR_ABORTED is now ignored and real load errors use a non-blocking message.

## Verified (2026-12-23, simulated devices only; NO real printer, drawer or scanner was used)
- `desktop`: 68 unit tests (18 new): ESC/POS bytes and command smuggling, private-address rule, target parsing (file:/serial:/http: refused),
  a fake network printer receives exactly the bytes, out-of-paper and offline status refuse and print nothing, off-network/bad port/
  unreachable printers, spooler call and error wording, the **real** PowerShell path reports an unknown printer as not installed, offline
  receipt dedupe and restart persistence, failures not remembered as printed, drawer bytes/target/rate guard, settings validation,
  pairing stores the token sealed (never plain in `hardware.json`), agent prints once and reports, failure reasons, report retry without
  reprint, rejected token unpairs.
- `frontend`: tsc clean; `test:offline` 105 pass (two new: desktop receipt and drawer redirects, no request to 127.0.0.1:8765).
- Real app, dev build and packaged exe (twice), against a simulated TCP printer and my throw-away API: `tests/e2e-hardware.cjs` saves
  settings in the Hardware window, test slip and drawer pulse reach the printer, the ERP page has no settings bridge, an offline
  receipt prints once (second request is a duplicate, injected kick bytes are stripped), the drawer pulse is fixed, junk is refused,
  a wrong pairing code is refused, pairing with the real backend works, an **online sale prints through the app's agent** and the
  server marks the job `printed`, unpair works. All earlier e2e tests (smoke, store, login, POS, offline, sync) still pass on the
  packaged exe; the security fuses are unchanged.

## Not verified / not done (please read)
- **No physical hardware was tested.** An Xprinter XP-80 (192.168.1.130) is installed on this PC, but nothing was sent to it (it would
  print paper and could kick a drawer). The Windows raw-spool success path, real paper-out/cover-open behaviour, the cutter, code pages
  other than 437, 58 mm width, and a real cash drawer on the printer's DK port are unproven. "Accepted by the printer" does not prove paper
  came out.
- `file:` targets are **not supported** in the desktop agent (the Python agent still has them); such a job fails with a clear message.
- No automatic receipt on every cash sale for *offline* sales beyond what the web till already requests; no kitchen/bar ticket routing
  test; no label printer; no customer display; no cash-drawer-only (no printer) devices; no scale. Not part of this phase.
- No UI in the ERP for hardware status (the bridge exposes only "printer chosen / paired"); problems show in the Hardware window and
  `logs/desktop.log`.
- Pairing tokens are sealed with Windows DPAPI (per Windows user); another Windows user on the PC must pair again.
- The web page's print-agent address allow-list of the Python agent has no equivalent here because no network port is opened.
- Electron `safeStorage` deprecation warnings remain (PHASE 8).

## Follow-up (2026-12-24): items from the first "not done" list
- **Serial / Bluetooth COM printers**: `serial:COM3` or `serial:COM3:19200` now work (Windows only; baud from a fixed list). Tested with
  a mocked sender and the real PowerShell path reporting a missing COM port. **No real serial printer was tried.**
- **Windows queue path**: after spooling, the job is watched in the print queue. A spooler error (paper out, cover, offline) or a job
  stuck for 25 s is reported as a failure and the job is removed from the queue, so a retry cannot print it twice. Compiled and
  checked that `Get-PrintJob` exists; the watching loop itself has **not** run against a real printer.
- **Reports survive a kill**: each outcome is written to `hardware.json` before it is reported, the job is marked "printing" first,
  and handled job ids are remembered (last 200). After a restart the report is sent; a job that was mid-print is reported as
  "closed while printing, check whether it came out" and is **never printed again**, even if the server offers it again.
- Still open: **no physical printer, drawer or paper-width/code-page test**. Needs the owner's OK to send a slip to the XP-80.
- Packaged hardware e2e failed once (till button not found), then passed 3 of 3 reruns: treat as a timing flake in the test.

## Branch base
- The branch now includes `production-darkmode-release` (graphite dark mode, green accents, restyled sign-in pages, 23 Dec) from the
  recovered repo (merged locally, nothing pushed). All suites were rerun on a freshly staged and packaged app after the merge.
