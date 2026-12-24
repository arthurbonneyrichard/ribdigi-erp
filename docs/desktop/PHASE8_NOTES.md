# PHASE 8: Security hardening (status)

Date: 2026-12-24. Branch `feature/ribdigi-windows-desktop`.

## Audit result: what was already in place (PHASES 2-7, re-checked)
- Fuses: RunAsNode, NODE_OPTIONS, Node inspector and file-protocol privileges off; cookie encryption, asar integrity and
  only-load-from-asar on (verified on the packaged exe again today).
- Every window: contextIsolation, sandbox, no Node, no webview, web security on. Preloads expose a frozen bridge; every page-facing IPC
  handler checks the sender is the top frame of the app's own origin; the Hardware window has its own preload and sender check.
- Navigation and `window.open` only to the configured ERP origin; external links https only; no browser permission granted.
- The local web server listens on 127.0.0.1 only, the per-launch secret reaches it through its environment (not the command line).
- Offline sales database: AES-256-GCM per row, key sealed by Windows, identifiers hashed, no plaintext passwords anywhere,
  pairing token sealed. `npm audit --omit=dev`: 0 vulnerabilities.

## Changed in this phase
1. **Deprecated `safeStorage` calls replaced** by the async API (`isAsyncEncryptionAvailable`, `encryptStringAsync`,
   `decryptStringAsync`) for the database key and the print-agent token. Proven in real Electron that both APIs read each other's
   output across a restart (same `v10` format), so tills already in the field keep working. The deprecation warnings no longer appear.
2. **Remote debugging closed in released builds.** A packaged app now exits (code 3) if started with `--remote-debugging-port/pipe`,
   `--remote-allow-origins`, `--inspect*` or `--js-flags`; before, any local program could launch it that way and drive the page and
   its bridge. The end-to-end tests place a marker file (`resources/allow-e2e-debug`) for the duration of a run and remove it.
   **The installer build (PHASE 10) must verify the marker is absent.**
3. **Redirects are guarded** (`will-redirect`), so an allowed page cannot bounce a window to another site.
4. **Developer tools close immediately** in a packaged app; certificate errors are always refused.
5. **Log redaction**: tokens, bearer headers, API keys and password-like values are masked before anything is written to the log
   (the logs did not contain any; this is a safety net).

## Verified (2026-12-24)
- 77 desktop unit tests (new: debugging switches, log redaction, async key protector), `tsc` clean.
- Dev build and packaged exe, against my throw-away API: smoke, store, login, POS, offline, sync, hardware all pass; new
  `e2e-hardening` proves the packaged app refuses to start with a debugging port and opens none.

## Not done (please read)
- **Device-bound sync credential.** Sync still hands the app the signed-in person's short-lived access token (PHASE 6). A credential
  made for the device would need a new backend endpoint, which the project rules ask not to invent; it needs your decision.
- **Outbound request allow-list.** The window can still load whatever the ERP's own pages load (CSP is the web app's). No Electron-side
  block of other origins, to avoid breaking payment or font providers without a list of them.
- **Not a penetration test.** Review and automated checks only; no external security assessment, no fuzzing of IPC inputs beyond the
  existing validators' unit tests.
- Dev-only dependency advisories remain (build tooling `tar`, `semver`, `minimatch`: 8 total, 1 high, none shipped in the app). A forced
  upgrade of electron-builder was not attempted.
- Code signing, auto-update integrity and installer checks belong to PHASE 10; the app is **unsigned**.
- Still unproven on real hardware and on Windows 10 (see earlier notes).
