# Server hardening (phase 8) - prepared, not applied

Nothing here has been run on any server. The files are ready for you to review and run.

- `harden-ubuntu.sh` - without a flag it only reports problems (firewall, public data-plane ports, SSH root and password login, fail2ban, auto-updates, pending reboot). With `--apply` it fixes them, with lock-out protection (see the header).
- `sshd-ribdigi.conf`, `fail2ban-jail.local` - the settings the script installs.
- `../../docker-compose.hardening.yml` - optional container privilege limits; untested, try on staging first.
- Backups: `../backup/` and `../dr/` already hold the encrypted off-site sync example and restore drill. They need your off-site storage account; give the backup job write-only (append-only) access so a compromised app cannot delete past backups.

Findings from reading `docker-compose.dokploy.yml`: Postgres, Redis, RabbitMQ and MinIO publish no host ports (good); the frontend already runs as a non-root read-only container (good); backend and Celery containers run with default privileges (hardening file addresses this); MinIO runs as root (`user: "0:0"`, left alone: changing it risks the stored files); the Dokploy first-time guide opens port 3000 to everyone "temporarily" (close it).
