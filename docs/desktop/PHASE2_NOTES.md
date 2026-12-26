# PHASE 2: Electron foundation (status)

Date: 2026-12-23. Branch `feature/ribdigi-windows-desktop`.

## Delivered
- `desktop/` Electron 45.8.2 + TypeScript 5.9 project, separate from `frontend/` and `backend/` (no existing file modified).
- Secure window: `contextIsolation`, no `nodeIntegration`, `sandbox`, `webSecurity`, no webviews; permissions denied by default;
  `will-navigate` and `window.open` blocked outside the ERP origin; only https links go to the system browser.
- IPC: one read-only channel (`ribdigi:app-info`) with allow-list and a sender check (top frame of the ERP origin only).
- Preload exposes one frozen object: `{ isDesktop, getAppInfo }`.
- Config: ERP address from `RIBDIGI_ERP_URL`, default `https://erp.ribdigihouse.com`. HTTPS only; plain http only for localhost.
- Splash screen, placeholder icon (the existing 512 px green R mark), electron-builder config, unsigned Windows build.

## Verified (2026-12-23, this machine, Windows 11)
- `npm test` in `desktop/`: 6 unit tests pass (window options, URL rules, navigation, IPC guard).
- `node tests/smoke.cjs`: launches the real app against a loopback page; the renderer has no `require` and no `process`,
  the bridge is frozen with exactly `getAppInfo` and `isDesktop`, and the IPC call returns the app info. Passed.
- Same smoke test against the packaged `release/win-unpacked/Ribdigi ERP Desktop.exe`: passed.
- `electron-builder --win --dir` builds. **The output is not signed** (no certificate configured).

## Not done / not verified
- No NSIS installer was built or installed (`npm run dist` untested; that is PHASE 10).
- Not tested on Windows 10, and not against the live hosted ERP (the smoke test uses a loopback stand-in).
- The icon is a placeholder, not a professional multi-size `.ico`.
- Content-Security-Policy: the hosted ERP sets its own; the desktop adds none yet.
- The local-server model for offline POS start (option B) is not built; the shell currently loads the hosted ERP only.
- Native modules, SQLite, sync, printing, device registration and updates are later phases.

## Notes
- npm 11 blocked package install scripts. The Electron binary was fetched with `node node_modules/electron/install.js`.
  A clean checkout needs the same step (or `npm approve-scripts electron`) before `npm start`.
- `release/` is about 250 MB and sits inside a OneDrive folder; it is git-ignored but OneDrive will sync it.
- `node --test` on a directory does not work on Node 24, so the test script names the file.
