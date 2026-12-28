# Installing Ribdigi ERP Desktop

For the person who sets up a till or an office PC.

## What you need

- Windows 11 (tested). Windows 10 64-bit should work but has **not been tested yet**.
- An internet connection for the first sign-in. After that the Point of Sale can keep selling without one (see OFFLINE_SYNC.md).
- A Ribdigi ERP company account (company code, email, password).
- About 600 MB of free disk space.

## Install

1. Get `Ribdigi-ERP-Desktop-Setup-<version>.exe` from your administrator.
2. Check it is the right file: compare its SHA-256 with the `.sha256` file that came with it.
   In PowerShell: `Get-FileHash .\Ribdigi-ERP-Desktop-Setup-<version>.exe -Algorithm SHA256`
3. Double-click it.
   - **The installer is not code-signed yet**, so Windows SmartScreen may say "Windows protected your PC".
     Only continue (More info, then Run anyway) if the file came from your administrator and the SHA-256 matches.
     Once a certificate is in place this warning goes away, and this page will say so.
4. Pick the install folder (the default is fine). It installs for **your Windows user only**, so no administrator password is needed.
5. Leave "Run Ribdigi ERP Desktop" ticked and press Finish.

A Desktop shortcut and a Start Menu entry are created.

## First start

1. A splash screen shows, then the sign-in page.
2. Sign in with your company code, email and password.
3. Choose **Open Point of Sale window** (Ctrl+Shift+P) for a till, or **Open ERP window** (Ctrl+Shift+E) for the full ERP.
   The app opens the window you used last.

## Connect the receipt printer and cash drawer

Window menu, then **Hardware settings** (Ctrl+Shift+H). See USER_GUIDE.md. Nothing prints until you press a test or make a sale.

## Where things live on the PC

| What | Where |
|---|---|
| The program | the install folder you chose (default `%LOCALAPPDATA%\Programs\Ribdigi ERP Desktop`) |
| Offline database, settings, logs | `%APPDATA%\Ribdigi ERP Desktop` |

The offline database is encrypted. Its key is sealed with your Windows sign-in (Windows DPAPI), so the files are useless on another PC or another Windows user.

## Update

If your build has an update address, the app asks before it downloads anything and again before it restarts. See RELEASE.md. Otherwise run the new installer over the old one. Your data stays.

## Uninstall

Settings, then Apps, then Ribdigi ERP Desktop, then Uninstall.

**Uninstalling does not delete `%APPDATA%\Ribdigi ERP Desktop`.** That folder can hold sales that were made offline and not yet sent. Before removing it by hand, open the app once with internet and let it send everything (TROUBLESHOOTING.md, "Waiting sales").
