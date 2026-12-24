# PHASE 10: Production installer and release (status)

**Status: the installer, release script, update service and docs are done and tested on this PC. The build is a PLACEHOLDER build and is UNSIGNED. It is not ready for customers.**

## What was built

- `npm run release` (`desktop/scripts/release.cjs`): tests, web build, installer, checks, manifest, SHA-256. Prints `ready for customers: NO` unless the addresses are real **and** a certificate is supplied.
- `scripts/verify-release.cjs`: refuses a build that has the debug marker, wrong fuses, tests/env files in the app archive, a missing web app, or a wrong API address.
- NSIS installer: per-user (no administrator password), choose folder, Desktop and Start Menu shortcuts, runs after finish. **Uninstall never deletes the local database.**
- Update service (`electron/services/updates.ts`, electron-updater, generic provider): off unless the build has a real https update address; asks before downloading; asks before restarting; never installs on quit; tells how many sales are waiting; refuses downgrades; says so when the build is unsigned. Window menu has **Check for updates**.
- Docs: `INSTALLATION.md`, `USER_GUIDE.md`, `RELEASE.md`, `TROUBLESHOOTING.md`, `OFFLINE_SYNC.md`.
- Dependency: `electron-updater` added; `semver` pinned to `^7.8.6` (clears the advisory it pulled in). `npm audit --omit=dev`: 0 vulnerabilities.

## Placeholders (need your answers)

| Setting | Placeholder used | Needed from you |
|---|---|---|
| `DESKTOP_API_URL` | `https://erp.example.com/api/v1` | production API address |
| `DESKTOP_UPDATE_URL` | `https://updates.example.com/ribdigi-desktop/` | where updates will be published |
| `CSC_LINK` / `CSC_KEY_PASSWORD` | none | a code-signing certificate, if one exists |

## Tested (this PC, Windows 11, placeholder build 0.1.0, then 0.1.1)

| Check | Result |
|---|---|
| Desktop unit tests | 93 pass (10 new for the update service) |
| `verify-release` | all checks pass (fuses, no debug marker, API address, no tests/env in the app archive) |
| Silent install to a scratch folder | exit 0; files, Start Menu and Desktop shortcuts, uninstall entry created |
| Installed app starts | window responding, local server refuses requests without the app secret (403), local database opens, log says "updates off: placeholder build" |
| Upgrade 0.1.0 to 0.1.1 over the same folder | exit 0; version 0.1.1; shortcuts kept; same data folder reopened |
| Uninstall | exit 0; folder emptied, uninstall entry and both shortcuts removed; **app data folder byte-for-byte unchanged (100 files, 8,153,019 bytes)** |
| Dev smoke test | pass |
| Debug marker in the installed build | absent |

Nothing was sent to the XP-80 printer. The real `%APPDATA%\Ribdigi ERP Desktop` folder was not touched; the installed app ran with a temporary profile.

## Not done / honest limits

- **Not code-signed.** No certificate exists, so SmartScreen will warn. Not claimed otherwise anywhere.
- **Placeholder addresses.** A build with them cannot reach a real server. The placeholder installer was never signed in against a real API.
- **Updates not tested end to end.** The logic is unit-tested with a fake updater. A real update needs a real public https host with `latest.yml`, which does not exist yet. The download, restart and "sales waiting" path against a real feed is untested. With an unsigned build, update integrity depends on the update host.
- **Windows 10 not tested.** Only Windows 11.
- **Clean-PC install not tested.** Installed on the development PC (which has Node, a browser, etc.).
- **Real hardware not tested** (printer, drawer, scanner, card/MoMo terminal), as in earlier phases. The one-slip test to the XP-80 was never approved, so it was not done.
- **Machine-wide (all users) install not offered**, per-user only.
- **Builds are not byte-reproducible** (the same source gave different SHA-256 values on rebuild), so always publish the hash of the file you ship.
- **Installer icon is a placeholder.**
- **No CI job** builds or tests the desktop (needs a Windows runner). Nothing was pushed or deployed.
- **Sync status note (added after the installer tests):** the web app now shows a small note inside the desktop app only when sales are waiting or need a decision (DesktopSyncBadge, with a Send now button). Its wording is unit-tested (3 tests, frontend 	est:lib now 84) and it type-checks, but it was **not looked at in a built, running app**, and the installers tested above were built before it existed. The next release build will include it.
- Open items carried from earlier phases: device-bound sync credential (not decided), two copies of the offline queue (browser and desktop database), `node:sqlite` is experimental.
- The 7 moderate advisories in build tooling remain (not shipped in the app).
