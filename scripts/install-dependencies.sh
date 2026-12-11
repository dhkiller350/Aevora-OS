#!/usr/bin/env bash
# Install everything needed to build/test Aevora OS 1.0 and publish APT updates
# from a Debian 13 (Trixie) amd64 machine. Uses the official Debian archive.
#
#   sudo scripts/install-dependencies.sh          build + QEMU test tools
#   sudo scripts/install-dependencies.sh --build  build tools only
set -Eeuo pipefail

trap 'printf "\n[install-dependencies] ERROR at line %s\n" "$LINENO" >&2' ERR

BUILD_PACKAGES=(
  live-build debootstrap xorriso squashfs-tools mtools dosfstools
  grub-common grub-pc-bin grub-efi-amd64-bin debian-archive-keyring
  curl git python3 xz-utils rsync ca-certificates util-linux
  apt-utils dpkg-dev gnupg gpgv openssh-client zip
)
TEST_PACKAGES=(qemu-system-x86 qemu-utils ovmf)

case "${1:-}" in
  "") packages=("${BUILD_PACKAGES[@]}" "${TEST_PACKAGES[@]}") ;;
  --build) packages=("${BUILD_PACKAGES[@]}") ;;
  *) echo "[install-dependencies] ERROR: unknown option $1 (use --build)." >&2; exit 2 ;;
esac

if [[ "$(id -u)" -ne 0 ]]; then
  echo "[install-dependencies] ERROR: run as root: sudo $0 $*" >&2
  exit 1
fi
if [[ -r /etc/os-release ]]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  if [[ "${ID:-}" != debian || "${VERSION_CODENAME:-}" != trixie ]]; then
    echo "[install-dependencies] WARNING: this host is ${PRETTY_NAME:-unknown}; Aevora OS 1.0 is supported only when built on Debian 13 (trixie)." >&2
  fi
fi

printf '[install-dependencies] Installing: %s\n' "${packages[*]}"
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${packages[@]}"
printf '[install-dependencies] Done. Next: scripts/preflight.sh\n'
