# Security assessment, phase 0 and 1 (25 Dec 2026)

Scope so far: a first read of the backend security code and the build of the event log and alert queue. This is not a full audit. Items marked "not yet checked" have not been looked at.

## Already in place (found in the code, covered by existing tests)
- Account lockout ladder (15/30/60/120 min), per-IP login buckets, generic 401 answers (`auth_guard.py`).
- TOTP and passkeys, optional at login (`LOGIN_2FA_ENABLED` defaults to false).
- Hash-chained, per-company audit log with a verify function (`audit.py`).
- Security headers and a nonce-based CSP (`middleware.py`, `frontend/proxy.ts`).
- Production refuses a weak `JWT_SECRET_KEY` (`config.py`).
- Server monitor with alerts to platform staff.

## Findings
- Medium: passwords use bcrypt, not Argon2id. bcrypt is acceptable. Changing the algorithm needs a rehash-on-login step, so it is planned, not done.
- Medium: `LOGIN_2FA_ENABLED` defaults to false. Production must set it true. Platform and company administrators are not yet forced to enrol (phase 5).
- Medium: failures were only written to a log line and the per-company audit log. The owner had no platform-wide event list and no push alert. Phase 1 adds both.
- Not yet checked: upload file-signature checks and malware scanning, tenant isolation tests across every route, database account privileges, row-level security, Docker and firewall settings, secrets in git history, dependency scans.

## Phase 1 status
- Fully implemented and tested: hash-chained `security_events` with tamper detection; durable `security_alerts` queue with retry and backoff, a cooldown that counts repeats instead of re-sending, and a stop after the maximum attempts; secrets redacted from event details; owner-only API under `/platform/security`; a lockout now records a HIGH event and queues one alert (7 tests).
- Implemented but awaiting configuration: email delivery needs the platform SMTP settings; the worker job `deliver_security_alerts` needs the Celery worker and beat restarted. Severity floor and cooldown are `SECURITY_ALERT_*` settings.
- Not implemented: WhatsApp and SMS channels, the Security Operations Centre screens, IP blocking, detection rules, honeypots, forced MFA, infrastructure hardening.

## Phase 2 and 3 status (detection and automatic blocking)
- Fully implemented and tested (26 tests): a front-door check (`SecurityDefenseMiddleware`) that refuses strong SQL-injection, script-injection, path-traversal and shell-command patterns in the URL and query string with a plain 403, records each one, and alerts on high severity. Harmless text such as "select", "O'Brien", "drop shipping" or "union jack" is tested as NOT an attack.
- Automatic IP blocking: 3 attack requests from one address in 10 minutes blocks it for 1 hour, then 24 hours, then 72 hours on repeat. Automatic blocks always expire. Loopback and the `SECURITY_IP_ALLOWLIST` are never blocked. A block lasting until lifted can only be made by the owner.
- Owner controls: list, add and lift blocks (`/platform/security/blocks`). The owner cannot block their own address.
- Fails open: if the security tables are unreachable, requests carry on.
- Limits: only the URL and query string are scanned, not request bodies. A shared office or phone network address that attacks would block everyone behind it for the block time. Cross-tenant attempts, privilege escalation, API abuse, upload and token-misuse detection are not wired yet. Blocks apply per app process cache for up to 10 seconds.
- Not yet checked: that the 403 front door behaves correctly behind the real reverse proxy (it relies on the existing trusted-proxy handling for the real client address).

## Phase 4 status (honeypots)
- Fully implemented and tested (5 tests): 13 decoy GET paths and 3 decoy POST sign-ins under `/api/v1` (for example `/admin/backup.sql`, `/.env`, `/phpmyadmin`, `/wp-login.php`). A hit records a HIGH `honeypot` event, queues an alert, blocks the address at once (expiring, 1 hour first) and answers a generic 404 or 401 after a 2 second delay.
- Isolation: the decoy handlers touch only the security event and block tables. The decoy sign-in never reads or stores the password. A test confirms no real route shares a decoy path. Real traffic is unaffected.
- Limits: decoys exist only on the API host. Scans of the web address itself (outside `/api`) are served by Next.js and are not caught; that needs a proxy rule. No decoy credentials are planted anywhere real. The honeypot is an in-app decoy, not a separate isolated machine. Switch off with `SECURITY_HONEYPOT_ENABLED=false`.

## Phase 5 status (identity and containment)
- Already existed and verified by reading the code: two-step sign-in is enforced for company admins, super admins and platform owners and admins (`TOTP_ENFORCED_ROLES`) whenever `LOGIN_2FA_ENABLED=true`, and production refuses to start with it off. Sessions list, revoke one and revoke others already existed.
- Fully implemented and tested (6 tests): fresh confirmation (`POST /auth/step-up`: password plus authenticator code when enrolled; a 5 minute token tied to one session, sent in `X-Step-Up`). It is required for blocking and unblocking IPs, sending a test alert, suspending an account and revoking someone's sessions. Wrong answers count toward the normal account lockout. Staff can suspend an account (disables it and ends its sessions) and revoke all sessions of any user. Users can sign out everywhere (`/auth/sessions/revoke-all`). A sign-in from a browser an account has not used before records a LOW `new_device` event.
- Behaviour change: the earlier block, unblock and test-alert routes now need the step-up header. The console screens must call `/auth/step-up` first.
- Not implemented: passwords stay on bcrypt (no Argon2id move, no breached-password check); the new-device event is not yet emailed to the user; no unusual-location detection; people with a passkey but no authenticator code confirm with the password only; the production setting `LOGIN_2FA_ENABLED=true` must be confirmed on the live server (not checked).

## Follow-up fixes and phase 7 screens
- Argon2id: new and changed passwords (and till passcodes) use Argon2id. Old bcrypt hashes still work and are replaced at the person's next sign-in. Tested, including the upgrade on sign-in. Needs `argon2-cffi` installed (added to `requirements.txt`); the Lifetime desktop backend gets it from the same file but its bundled-Python build has not been rebuilt or tested.
- Breached-password check: Have I Been Pwned range API, sending only the first 5 characters of a SHA-1 (tested that nothing longer is sent, and that an outage fails open). Default `PASSWORD_BREACH_CHECK=auto` = on in production only, so it also needs the server to reach the internet. Applies where passwords are set through the existing strength check.
- Passkey-only people now confirm with password plus a one-time code emailed to them (10 minutes, one use). Needs working SMTP.
- New browser or new network (IPv4 /16, IPv6 /48; not a physical location) is recorded and the person is emailed. A new network for platform staff is MEDIUM and alerts the owner. Not done: true geographic location (no geolocation data source approved).
- Security Operations Centre screen at `/platform/security` (owner console, System section): status, counts, incidents with severity filter, blocked IPs with block and unblock, sign-in threats with end-sessions and suspend, honeypot activity, alert delivery with test alert, top sources, log integrity check. Critical buttons ask for the password again. Type-checks; not yet viewed in a browser, so layout is unverified.
- `LOGIN_2FA_ENABLED` on the live server: not checked (no safe read-only way from here). The app refuses to start in production without it, and the Server health launch checks list it.

## Deploy notes
- Migrations `20261225_0275` and `20261225_0276` are additive and follow `20261207_0273`. The licence branch also adds a migration after 0273; whichever merges second must be re-pointed.
- Nothing here has been deployed or run against production.
