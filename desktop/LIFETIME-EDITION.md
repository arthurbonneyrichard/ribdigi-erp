# Ribdigi ERP Lifetime (own-machine edition)

The whole ERP runs on the customer's computer: the web app, the backend (same FastAPI code) and a SQLite database.
No Ribdigi server is used. Internet is only needed for features that are online by nature (email, Mobile Money, online store).

## Sell one
1. Customer installs `Ribdigi-ERP-Lifetime-Setup-<version>.exe` and starts it. It shows a **computer code**.
2. Customer sends you the code. You make their licence (on your computer, with your private key):
   `node tools/licence.cjs issue --key <private.pem> --company "Acme Shop" --slug acme --email boss@acme.com --machine <CODE> --out acme.ribdigi-licence`
   (leave out `--machine` for a licence that works on any computer.)
3. Customer chooses the file. The company is created and a one-time administrator password is shown (and can be copied).
4. They sign in with company code = slug, the email, and that password. Their data stays in `%APPDATA%\Ribdigi ERP Lifetime\local-data`.

## Build
- Once: `node tools/licence.cjs keygen C:\Users\<you>\ribdigi-licence-keys` (keep the private key OUT of the repo, back it up).
- `npm run release-local` -> `release-local/Ribdigi-ERP-Lifetime-Setup-<version>.exe` (+ sha256, manifest). Needs Python 3.12 on the build PC.
- Test: `E2E_EXE=<win-unpacked exe> E2E_LICENCE_KEY=<private.pem> RIBDIGI_LOCAL_PORT=47835 node tests/e2e-lifetime.cjs`.

## Limits (be honest with customers)
- No background jobs: scheduled backups, recurring expenses, reminders and emails queued for later do not run (no Celery/Redis). Manual backup works.
- One company, one PC. No multi-device sync; other PCs cannot use it.
- Updates are manual: a new installer. Newer versions add missing database columns on start (`schema_align`), but a risky migration needs a tested upgrade path first.
- The licence is checked offline with a signed file. It stops casual copying and ties a licence to a company and (optionally) a computer. It cannot stop a determined person who edits the program on their own PC.
- Back up the customer's `local-data` folder: it holds their only copy of the books. Uninstalling does not delete it.
- Installer is unsigned until a code-signing certificate is supplied.
