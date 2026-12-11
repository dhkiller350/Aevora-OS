#!/usr/bin/env bash
# Stage the browser desktop on an already installed Debian Trixie machine.
# No user account, login, installer, or package configuration is changed.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODE="${1:---check}"
if [[ $# -gt 1 || ( "$MODE" != --check && "$MODE" != --apply ) ]]; then
  echo "Usage: scripts/stage-eggs-desktop.sh [--check|--apply]" >&2
  exit 64
fi

die() { printf '[eggs-desktop] ERROR: %s\n' "$*" >&2; exit 1; }

[[ -r /etc/os-release ]] || die "/etc/os-release is missing"
# shellcheck source=/dev/null
. /etc/os-release
[[ "${ID:-}" == debian && "${VERSION_CODENAME:-}" == trixie ]] ||
  die "An already installed Debian Trixie host is required."
[[ "$(dpkg --print-architecture)" == amd64 ]] || die "Only amd64 is supported."
if grep -qw 'boot=live' /proc/cmdline || [[ -e /run/live ]]; then
  die "Do not stage on a live system; this workflow starts from an installed host."
fi
for binary in python3 firefox-esr xfce4-session systemctl; do
  command -v "$binary" >/dev/null 2>&1 || die "$binary is missing; install the desktop prerequisites first."
done
[[ -s "$ROOT/apps/desktop/index.html" && -s "$ROOT/apps/registry.json" ]] ||
  die "Aevora application assets are missing."
[[ -s "$ROOT/branding/aevora-home-wallpaper.png" ]] || die "Home wallpaper is missing."
[[ -s "$ROOT/branding/aevora-lock-wallpaper.png" ]] || die "Lock wallpaper is missing."

# Fail rather than overwrite another installation or user customization.
for path in /opt/aevora /usr/share/backgrounds/aevora \
  /etc/systemd/system/aevora-eggs-preview.service \
  /etc/xdg/autostart/aevora-eggs-browser.desktop; do
  [[ ! -e "$path" && ! -L "$path" ]] || die "$path already exists; refusing to overwrite it."
done
echo "[eggs-desktop] Preflight passed. No files changed."
[[ "$MODE" == --apply ]] || exit 0
[[ "$EUID" -eq 0 ]] || die "--apply requires root."

install -d -m 0755 /opt/aevora /usr/share/backgrounds/aevora
cp -a -- "$ROOT/apps" "$ROOT/branding" /opt/aevora/
chown -R root:root /opt/aevora
chmod -R go-w,a+rX /opt/aevora
install -m 0644 "$ROOT/branding/aevora-home-wallpaper.png" /usr/share/backgrounds/aevora/
install -m 0644 "$ROOT/branding/aevora-lock-wallpaper.png" /usr/share/backgrounds/aevora/
install -m 0644 "$ROOT/scripts/eggs-assets/aevora-eggs-preview.service" /etc/systemd/system/
install -m 0644 "$ROOT/scripts/eggs-assets/aevora-eggs-browser.desktop" /etc/xdg/autostart/
systemctl daemon-reload
systemctl enable --now aevora-eggs-preview.service
echo "[eggs-desktop] Browser preview staged. Log into XFCE to open it; verify it before remastering."