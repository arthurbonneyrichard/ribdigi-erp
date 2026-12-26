# Ribdigi ERP Lifetime (own-machine edition)

The whole ERP runs on the customer's computer: the web app, the backend (same FastAPI code) and a SQLite database.
No Ribdigi server is used. Internet is only needed for features that are online by nature (email, Mobile Money, online store).

## Sell one
**Online activation (needs the server once):**
1. Owner console -> **Lifetime licences** -> make a code for the customer (company name, company code, administrator email). Copy the code: it is shown once.
2. Customer installs the app, types the code in the Activate window. The server signs a licence for that computer; after that the app works offline.
3. A code works on one computer. Lost or replaced computer: **Move to a new computer** on the same row, then activate again there.

**Licence file (no internet at all):** the customer sends the computer code shown in the Activate window; you run
`node tools/licence.cjs issue --key <private.pem> --company "Acme Shop" --slug acme --email boss@acme.com --machine <CODE> --out acme.ribdigi-licence` and send the file.

First start: a company is created from the licence and a one-time administrator password is shown (copy it). Sign in with company code = slug.
Data lives in `%APPDATA%\Ribdigi ERP Lifetime\local-data`.

## More than one device in the shop
The main PC holds the only copy of the data. Other computers, tablets and phones on the same shop network can open the ERP through it:
1. On the main PC: **Window -> Other devices on this network...** -> read the notice -> **Turn on**. Windows then asks permission (shield prompt) to add one firewall rule for that port, limited to your own network: say Yes.
2. The window shows an address such as `https://192.168.1.20:47833`. On the other device open it in a browser and sign in with a normal ERP account.
3. To remove the browser's "not secure" warning, do this once on each device: open `http://<PC address>:47833/install-certificate` and follow the steps (Android, iPhone, Windows). The app has its own small certificate authority for the shop; it can only vouch for private-network addresses. The security number on that page must match the one in the main PC's dialog. Until then, Advanced then Continue still works and the connection is encrypted. Give the main PC a fixed address in the router. Typing the address without `https://` is redirected for you.
How it is kept safe: it is off until turned on; only the app's own HTTPS door listens on the network (the ERP and data service stay on 127.0.0.1); only private (shop network) addresses are served, never the internet; at most 5 different devices in 15 minutes (set `RIBDIGI_LAN_MAX_DEVICES` to change, 1 to 50); each person needs their own account. Do not forward a router port to the PC.
Limits: the main PC must be on with the ERP open; printers and the cash drawer stay on the main PC; offline selling on a tablet is not available this way; use it only on a network you trust, never public wifi. For a bigger business use **Move my data to the Ribdigi server**.

### One installer for both
The Lifetime installer (`npm run release-local`) is the one to give customers. The first time it opens on a computer it asks: **main computer**, **another computer in the shop**, or **use the online Ribdigi server** (the hosted service at erp.ribdigihouse.com: the data stays online and nothing is stored on this computer; it needs the internet and uses its own folder `Ribdigi ERP Online`). The answer is remembered (`%APPDATA%\Ribdigi ERP\role.json`) and can be changed with **Window -> Change what this computer is...** (nothing is deleted; the app restarts). An existing Lifetime computer is asked too (the question says its data is kept; choosing main computer keeps everything). The separate Client installer below is the same Client in a smaller package (no data service); it never asks.

### Ribdigi ERP Client (other Windows computers)
`Ribdigi-ERP-Client-Setup-<version>.exe` is a small app for the other Windows computers in the shop. It holds no data. Build it with `npm run release-client`.
1. Turn on **Window -> Other devices on this network...** on the main PC (as above).
2. Install the Client on the other computer and open it. Type the main PC's address (numbers, e.g. `192.168.1.104`).
3. It shows a security number. It must match the number in the main PC's dialog. Press **Yes, it matches**. Nothing is saved until you do.
From then on the Client trusts only a certificate from that shop's authority that names that address, so there is no browser warning and no certificate to install. If the main PC is off it asks what to do. **Window -> Connect to a different main computer...** changes it. The Client can drive its own receipt printer and cash drawer (Hardware settings). Same limits as above: the main PC must be on; no offline selling. Like the other installers it is unsigned.

## Backup and a new computer
- **Window -> Back up my data** (Ctrl+Shift+B): one password-protected `.ribdigi-backup` file (database, keys, uploads). The app reminds weekly.
- New or replacement PC: install, activate (move the code first if the old PC is gone), choose **Restore from a backup**, pick the file, type its password. The backup must be for the same company as the licence.
- Lost password = lost backup; nobody can open it.

## Move to the Ribdigi server (subscription)
1. In the app: **Window -> Move my data to the Ribdigi server** -> a password-protected `.ribdigi-export` file (a copy; nothing is removed).
2. On the server, create the company and its subscription as usual. The company administrator opens **Backup -> Move a Lifetime company here**, picks the file, enters the password, **Check file**, then **Import**.
3. Only a company with no products, sales, journals or expenses can take an import. Sign-in accounts are not moved (create users again). Records keep their ids.

## Server setup for online activation (not done by the app)
- Set `LICENCE_SIGNING_KEY` (the private key PEM) as a secret setting on the server; run the migration `20261224_0274` (re-point `down_revision` at the live head first).
- Build the installer with `DESKTOP_ACTIVATION_URL=https://<your-erp>/api/v1 npm run release-local`. Without it the app accepts licence files only.

## Build
- Once: `node tools/licence.cjs keygen C:\Users\<you>\ribdigi-licence-keys` (keep the private key OUT of the repo, back it up).
- `npm run release-local` -> `release-local/Ribdigi-ERP-Setup-<version>.exe` (+ sha256, manifest). Needs Python 3.12 on the build PC.
- Test: `E2E_EXE=<win-unpacked exe> E2E_LICENCE_KEY=<private.pem> RIBDIGI_LOCAL_PORT=47835 node tests/e2e-lifetime.cjs`.

## Limits (be honest with customers)
- No background jobs: scheduled backups, recurring expenses, reminders and emails queued for later do not run (no Celery/Redis). Manual backup works.
- One company, one main PC. Other devices on the shop network can use it through that PC (see below); there is no sync between separate copies.
- Updates are manual: a new installer. Newer versions add missing database columns on start (`schema_align`), but a risky migration needs a tested upgrade path first.
- The licence is checked offline with a signed file. It stops casual copying and ties a licence to a company and (optionally) a computer. It cannot stop a determined person who edits the program on their own PC.
- Back up the customer's `local-data` folder: it holds their only copy of the books. Uninstalling does not delete it.
- Installer is unsigned until a code-signing certificate is supplied.

## Installer downloads (owner console)
Owner console -> **Lifetime licences and installers** -> **Installers**: upload the newest `.exe` of each product (Lifetime, Desktop cloud) and download it from there. A new upload replaces the old file, so only the latest is kept. Files are in the server's `MEDIA_DIR/platform-software` (not covered by company backups: keep your own copy). Large uploads also need the web proxy in front of the server to allow a body of about 200 MB or more.

### Plans and prices
See `LIFETIME-PRICES.md`: Starter GH₵3,500, Business GH₵6,500, extra branch GH₵3,000. The plan is signed into the licence and limits devices and branches; a licence without a plan has no limits.

### Forgotten passwords
- **Staff:** an administrator sets a new password in Users.
- **Administrator:** the sign-in page's reset link works only if the company has set up email (Company, Email). Otherwise, on the main computer open **Window, Reset the administrator password**. It signs that administrator out everywhere, lifts any sign-in lock, and is written to the audit log. It exists only in the desktop app on the main computer: the web page and the shop network cannot reach it. Anyone signed in to Windows on the main computer with the app open can use it, as they already have the data files.
