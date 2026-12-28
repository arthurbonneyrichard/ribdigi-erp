# Troubleshooting

Logs: `%APPDATA%\Ribdigi ERP Desktop\logs`. Passwords, tokens and keys are masked in them.

## Windows says "protected your PC" when installing

The installer is not signed yet. Check the file's SHA-256 against the `.sha256` file, then More info, Run anyway. See INSTALLATION.md.

## The app opens but the page does not load / "Cannot open the page"

- The built-in web server may have been blocked by security software. Allow `Ribdigi ERP Desktop.exe`.
- Another program may be using port **47831** on this PC. Close it, or ask your administrator to set `RIBDIGI_LOCAL_PORT`.
  (The port is fixed on purpose: the offline data is tied to it.)
- Restart the app.

## I cannot sign in

- Check the company code, email and password.
- Check the internet. The first sign-in always needs it.
- After several wrong tries the account locks for a while, as in the browser.

## Waiting sales

The till shows sales waiting to send, or the app reports them when updating.

1. Keep the PC on, online, and signed in.
2. Wait a minute. They send by themselves.
3. If they stay: sign out and in again (the sync needs a fresh sign-in).
4. A sale marked as a conflict needs a decision in the web screen.

Never delete `%APPDATA%\Ribdigi ERP Desktop` while sales are waiting.

## Receipt does not print

1. Hardware window: press **Test print**.
2. "not installed": the printer name in the setting does not match Windows. Pick it again from the list.
3. "out of paper", "cover open", "offline": fix the printer; the receipt stays queued.
4. Network printer: the address must be a private address on your shop network. Public addresses are refused.
5. "The app closed while printing. Check whether the receipt came out": look at the paper before printing it again.

## Cash drawer does not open

- The drawer opens through the printer's drawer port (RJ11 cable). Press **Test drawer**.
- A drawer can only be opened once every half second.

## The app will not start from a command line with a debugging option

By design. The installed app refuses `--remote-debugging-port`, `--inspect` and similar switches so nobody can attach to it.

## Update says "not set up"

This build has no update address. Install the newer installer by hand.

## Still stuck

Send your administrator the newest file in the logs folder and the version (Window menu, **Check for updates**, or the installer file name).
