# Releasing Ribdigi ERP Desktop

For the person who builds and publishes the installer. **Nothing here deploys anything by itself.** The script builds files on this PC; uploading them is a separate, deliberate step.

## The three settings you must provide

These are still **placeholders**. Until you set them, every build is marked `PLACEHOLDER-NOT-FOR-CUSTOMERS`.

| Setting | What it is | Placeholder now |
|---|---|---|
| `DESKTOP_API_URL` | the cloud API the app talks to, e.g. `https://erp.yourcompany.com/api/v1` | `https://erp.example.com/api/v1` |
| `DESKTOP_UPDATE_URL` | the https folder that will hold `latest.yml` and the installer | `https://updates.example.com/ribdigi-desktop/` |
| `CSC_LINK` and `CSC_KEY_PASSWORD` | the code-signing certificate (file path or base64) and its password | none, so **unsigned** |

The API address is built into the app. A different address needs a different build.

## Build

```powershell
cd desktop
$env:DESKTOP_API_URL    = 'https://erp.yourcompany.com/api/v1'
$env:DESKTOP_UPDATE_URL = 'https://updates.yourcompany.com/ribdigi-desktop/'
# $env:CSC_LINK = 'C:\certs\ribdigi.pfx'; $env:CSC_KEY_PASSWORD = '...'   # only when you have a certificate
npm run release
```

The script:

1. runs the unit tests (`SKIP_TESTS=1` skips them; not for a real release),
2. builds the web app for your API address (`SKIP_STAGE=1` reuses it when it was built for the same address),
3. writes `resources/release-info.json` (version, addresses, signed or not, placeholder or not),
4. builds the installer with electron-builder,
5. runs `scripts/verify-release.cjs` (below),
6. writes `release/RELEASE-MANIFEST.json` and a `.sha256` file.

It prints `ready for customers: yes` **only** when the addresses are real **and** a certificate was supplied. Otherwise it says NO.

### What `verify-release` checks

- the test-only debugging marker `resources/allow-e2e-debug` is **absent**,
- the security fuses are set (RunAsNode, NODE_OPTIONS and the inspector off; cookie encryption, asar integrity and "only load from asar" on; file-protocol privileges off),
- no tests, env files or source maps among our own files in `app.asar`,
- the web app is bundled and its API rewrites point at the address you gave,
- for a non-placeholder build, the throwaway test API address is not baked in.

The build fails if any check fails.

## Output (folder `desktop/release`)

| File | Use |
|---|---|
| `Ribdigi-ERP-Desktop-Setup-<version>.exe` | the installer (a placeholder build has `-PLACEHOLDER-NOT-FOR-CUSTOMERS` in its name) |
| `...exe.blockmap`, `latest.yml` | update files |
| `...exe.sha256` | for customers to check the download |
| `RELEASE-MANIFEST.json` | size, hash, signed or not, placeholder or not |

## Signing

**The installer is unsigned until you supply a certificate.** Windows SmartScreen will warn on first run. Never call an unsigned build signed. The manifest records `signed: false`.

When you have a certificate (a standard OV or EV code-signing certificate from a certificate authority), set `CSC_LINK` and `CSC_KEY_PASSWORD` and build again. Then check the result yourself: right-click the `.exe`, Properties, Digital Signatures. An EV certificate removes the SmartScreen warning immediately; an OV certificate builds reputation over time.

## Updates

1. Put `latest.yml`, the `.exe` and the `.exe.blockmap` in the folder at `DESKTOP_UPDATE_URL`. It must be https on a public host.
2. Installed apps check 30 seconds after start, every 6 hours, and when someone chooses Window, **Check for updates**.
3. The app **asks** before downloading and **asks again** before restarting. Nothing downloads or installs silently, and nothing installs when the app is simply closed.
4. When sales are waiting to be sent, the restart question says how many. They are kept in the local database and sent after the restart.
5. A build with a placeholder, missing or non-https update address has updates **off**.

**Trust:** an unsigned update is checked only by the hash in `latest.yml`, which comes from the same host. Whoever controls that host controls what customers install. Protect the host, and prefer to switch updates on only once the installer is signed.

Not decided yet: where the update folder lives (your own web server, object storage, a release host). Pick one and set `DESKTOP_UPDATE_URL`.

## Before you hand a build to a customer

- [ ] `ready for customers: yes` in the build output (real addresses and signed)
- [ ] `verify-release` passed
- [ ] installed on a clean Windows PC and signed in against the real API
- [ ] a receipt printed and the drawer opened on the shop's real hardware (not yet done for any build)
- [ ] an offline sale made and sent on that PC
- [ ] tested on Windows 10 if any customer uses it (not yet done)
- [ ] SHA-256 shared with the installer

## Versions

Bump `version` in `desktop/package.json` for each release. Updates only move forward; the app never downgrades itself.
