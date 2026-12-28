# Offline selling and sync

## What is stored where

- The web page keeps an encrypted offline queue in the browser storage of its own window.
- The desktop app keeps a **second, durable copy** in an encrypted SQLite database in `%APPDATA%\Ribdigi ERP Desktop`.
  Every row is encrypted (AES-256-GCM). The key is sealed with Windows DPAPI.
- These are two copies of the same sale, not two sales. Each sale carries one `client_request_id`, and the server accepts a given id only once.

## What happens to a sale made offline

1. The till saves it in both places and prints the receipt as usual.
2. The background sync tries to send it when the PC is online and someone is signed in.
3. The server re-checks permissions, prices and totals. **The server is the authority.**
4. On success the row becomes `synced`.

## States

| State | Meaning |
|---|---|
| pending | saved on this PC, not sent yet |
| syncing | being sent right now. If the app closes meanwhile it goes back to pending |
| synced | the server has it. Final |
| conflict | the server refused or changed something (for example a price). It needs a person to decide in the web screen |

## Rules the app keeps

- A sale that is not `synced` is **never deleted**: not by uninstalling, not by errors, not by a corrupt database (a damaged file is set aside and the newest backup restored).
- Sending the same sale twice is harmless, the server ignores the repeat.
- Sync needs someone signed in. The page hands the app a short-lived access token that is kept in memory only and dropped on sign-out. The app **does not store a refresh token**.
- Backups of the local database are made automatically (last 7 kept).

## What offline does not cover

- Live payment checks: offline, card, Mobile Money and bank transfer are only recorded (the cashier must already have confirmed them). The till sends no phone prompt. Wallet, gift card and loyalty points are online only.
- Changing prices, stock or customers: those are online actions.
- Conflicts: resolved in the web screen, not automatically.
- Before anyone has ever signed in on a PC there is nothing to sync.

## Checking on it

- Hardware window or support: ask your administrator to read `%APPDATA%\Ribdigi ERP Desktop\logs`. Logs never contain passwords or tokens.
- If the till says sales are waiting, keep the PC on and online. They send by themselves.

## Honest limits of the testing so far

Offline selling was tested end to end with a **single cash sale** against a test server. Larger batches, long outages and many tills at once were not tested.
