#!/usr/bin/env bash
# Ribdigi VPS hardening for Ubuntu 22.04/24.04.  NOT RUN by anyone yet: review, then run on the server.
#
#   sudo ./harden-ubuntu.sh            # CHECK ONLY: prints what is wrong, changes nothing
#   sudo ./harden-ubuntu.sh --apply    # applies firewall, SSH drop-in, fail2ban, auto-updates
#
# Safety rules built in (so you cannot lock yourself out):
#  * never touches SSH unless a non-root user with an authorized_keys file exists;
#  * validates sshd config with `sshd -t` before reloading, and keeps your current session open;
#  * the firewall allows SSH BEFORE it is switched on;
#  * the Dokploy UI port (3000) is NOT opened by this script: reach it through an HTTPS domain or
#    an SSH tunnel (ssh -L 3000:localhost:3000 you@server).
set -euo pipefail
APPLY=0; [[ "${1:-}" == "--apply" ]] && APPLY=1
HERE="$(cd "$(dirname "$0")" && pwd)"
problems=0
say()  { printf '%s\n' "$*"; }
bad()  { printf 'PROBLEM: %s\n' "$*"; problems=$((problems+1)); }
good() { printf 'ok:      %s\n' "$*"; }
[[ $EUID -eq 0 ]] || { say "Run with sudo."; exit 1; }

# ---- 1. facts ----------------------------------------------------------------------------------
KEYUSER=""
for u in $(awk -F: '$3>=1000 && $1!="nobody"{print $1}' /etc/passwd); do
  if [[ -s "/home/$u/.ssh/authorized_keys" ]] && id -nG "$u" | grep -qwE 'sudo|admin'; then KEYUSER="$u"; break; fi
done
[[ -n "$KEYUSER" ]] && good "sudo user with an SSH key exists: $KEYUSER" || bad "no non-root sudo user with an SSH key: SSH changes will be skipped"

# ---- 2. firewall ---------------------------------------------------------------------------------
if ufw status | grep -q "Status: active"; then good "ufw is active"; else bad "ufw is not active"; fi
for p in 5432 6379 5672 15672 9000 9001 8000; do
  if ss -ltnH "( sport = :$p )" | grep -qv '127.0.0.1\|::1'; then bad "port $p listens on a public address"; fi
done
if ss -ltnH "( sport = :3000 )" | grep -qv '127.0.0.1\|::1'; then bad "Dokploy UI (3000) is reachable from outside"; fi

# ---- 3. SSH -----------------------------------------------------------------------------------------
eff() { sshd -T 2>/dev/null | awk -v k="$1" '$1==k{print $2}'; }
[[ "$(eff permitrootlogin)" == "no" ]] && good "root SSH login off" || bad "root SSH login is allowed ($(eff permitrootlogin))"
[[ "$(eff passwordauthentication)" == "no" ]] && good "SSH password login off" || bad "SSH password login is on"

# ---- 4. other layers --------------------------------------------------------------------------------
systemctl is-active --quiet fail2ban && good "fail2ban running" || bad "fail2ban not running"
dpkg -s unattended-upgrades >/dev/null 2>&1 && good "unattended-upgrades installed" || bad "unattended-upgrades missing"
[[ -f /var/run/reboot-required ]] && bad "a reboot is pending after updates" || good "no reboot pending"

say; say "$problems problem(s) found."
[[ $APPLY -eq 1 ]] || { say "Check only. Re-run with --apply to fix."; exit 0; }

# ---- apply --------------------------------------------------------------------------------------------
export DEBIAN_FRONTEND=noninteractive
apt-get update -y && apt-get install -y ufw fail2ban unattended-upgrades

# firewall: SSH first, then default deny
ufw allow OpenSSH; ufw allow 80/tcp; ufw allow 443/tcp
ufw default deny incoming; ufw default allow outgoing
ufw --force enable
# Note: Docker publishes ports around ufw. The compose files publish no data-plane ports; keep it so.

# fail2ban
install -m 0644 "$HERE/fail2ban-jail.local" /etc/fail2ban/jail.d/ribdigi.local
systemctl enable --now fail2ban && systemctl reload fail2ban

# automatic security updates
printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' > /etc/apt/apt.conf.d/20auto-upgrades

# SSH, only when a key user exists
if [[ -n "$KEYUSER" ]]; then
  install -m 0644 "$HERE/sshd-ribdigi.conf" /etc/ssh/sshd_config.d/10-ribdigi.conf
  if sshd -t; then systemctl reload ssh || systemctl reload sshd; say "SSH hardened. TEST A NEW SSH LOGIN BEFORE CLOSING THIS ONE."
  else rm -f /etc/ssh/sshd_config.d/10-ribdigi.conf; say "sshd config invalid: reverted."; fi
else
  say "SSH left unchanged (no key user)."
fi
say "Done. Re-run without --apply to confirm."
