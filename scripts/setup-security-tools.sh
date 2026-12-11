#!/usr/bin/env bash
set -Eeuo pipefail

trap 'printf "\n[setup-security-tools] ERROR at line %s\n" "$LINENO" >&2' ERR
if [[ "${1:-}" != "--apply" ]]; then
  cat <<'EOF'
Usage: scripts/setup-security-tools.sh --apply

This command installs the reviewed Debian/Ubuntu security toolchain and must
be run explicitly on the target Linux host as root. It never runs in Replit
automatically.
EOF
  exit 2
fi
[[ "${EUID}" -eq 0 ]] || { echo "[setup-security-tools] ERROR: run as root on Debian/Ubuntu." >&2; exit 1; }
command -v apt-get >/dev/null 2>&1 || { echo "[setup-security-tools] ERROR: apt-get is required." >&2; exit 1; }
source /etc/os-release
case "${ID:-}" in
  debian|ubuntu) ;;
  *) echo "[setup-security-tools] ERROR: supported hosts are Debian and Ubuntu." >&2; exit 1 ;;
esac

apt-get update
apt-get install -y \
  auditd apparmor apparmor-utils cryptsetup fail2ban \
  gnupg nftables openssl unattended-upgrades
printf '[setup-security-tools] Toolchain installed. Review and load services/security/nftables.conf before enabling it.\n'