# PHASE 3: ERP authentication and integration (status)

Date: 2026-12-23. Branch `feature/ribdigi-windows-desktop`.

## Design (decided, option B from the audit)
- The packaged web app (Next.js standalone) is started by the desktop on `127.0.0.1:47831` and the window loads it.
  Sign-in and all API calls use the web app's existing relative `/api/v1` path; the local server forwards that to the
  cloud API. The web code, tokens, lockout rules and tenant headers are unchanged.
- **The port is fixed on purpose.** The web app keeps its encrypted sign-in and offline sales in IndexedDB, which the
  browser ties to the origin. A different port on the next launch would lose them. If the port is taken the app stops
  with a clear message instead of picking another one (`RIBDIGI_LOCAL_PORT` can change it, once, deliberately).
- The cloud API address is **baked into the build** (Next.js rewrites): `DESKTOP_API_URL=https://<host>/api/v1 npm run stage-web`.
  No default is guessed. I have not verified the production API host; set it yourself.
- `RIBDIGI_ERP_URL` still loads another address directly (remote mode, HTTPS only, for development).
- The web server runs with Electron's own Node (`ELECTRON_RUN_AS_NODE`), bound to loopback, with a minimal environment.
  It holds no secrets and never talks to PostgreSQL, Redis or RabbitMQ.
- The desktop marks its user agent (`RibdigiDesktop/<version>`) and the till reports `desktop-<version>` as `app_version`
  (heartbeat and offline grant) instead of `web`. Small additive frontend change: `frontend/lib/desktop.ts`.

## Verified (2026-12-23, Windows 11, local test company on a throw-away SQLite API, not production)
- `desktop`: 12 unit tests pass (config modes, port rules, navigation, IPC guard, local-server start/refuse/stop).
- `frontend`: `tsc --noEmit` clean; `npm run test:offline` 99 pass.
- Real end to end (`tests/e2e-login.cjs`): shell starts the bundled web app, the real login page opens, an Admin sign-in
  (company code, email, password) reaches `/dashboard`, the app is closed and reopened with the same profile and is still
  signed in. Passed on the dev build 3 times and on the packaged `.exe` once.
- The bridge is frozen with exactly `getAppInfo`, `isDesktop`, `version`; the renderer has no `require` or `process`.

## Found, not fixed
1. **First sign-in click is ignored on a fresh profile** (every run: attempt 1 stays on the login page, attempt 2 works).
   Likely the click lands before the page is ready. I did not check whether a normal browser does the same, so I cannot say
   whether this is desktop-specific. The test retries; a user would just press Sign in again.
2. **Electron fuses are at defaults** in the packaged exe: `RunAsNode`, `NodeOptions` env var and inspect arguments are
   enabled, cookie encryption is off, asar integrity is off. `RunAsNode` is currently used to start the web server.
   PHASE 8 should switch the server to `utilityProcess` and then flip these fuses.
3. Any local program can reach `127.0.0.1:47831`. The server only forwards requests that carry the user's own token, but a
   per-launch secret is worth considering in PHASE 8.
4. electron-builder drops `node_modules` from `extraResources`, so `scripts/after-pack.cjs` copies the web app in by hand.
5. The packaged app is large (`resources/web` plus Electron). Installer size is not measured yet.

## Not done / not verified
- Only the **Admin** sign-in was exercised. User sign-in (username), 2FA, passkeys, till passcode lock, and password reset in
  the shell are untested. WebAuthn may behave differently inside Electron and is **not verified**.
- Not run against the production API, not on Windows 10, no NSIS installer.
- No desktop-side token vault (Windows DPAPI) yet. The web app's own encrypted IndexedDB storage is used. A background sync
  engine (PHASE 6) will need one.
- Offline start of the shell works only in the sense that the pages are served locally; offline selling itself is the existing
  web queue, unchanged, and was not exercised in the shell.
- Full ERP module walk-through per industry was not done.
