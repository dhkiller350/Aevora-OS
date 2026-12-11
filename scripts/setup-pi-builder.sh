#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -m)" != "aarch64" ]]; then
  echo "[pi-builder] ERROR: run this on a 64-bit Raspberry Pi OS/Debian host." >&2
  exit 1
fi
if [[ "$(id -u)" -ne 0 ]]; then
  echo "[pi-builder] ERROR: run as root on the Pi builder." >&2
  exit 1
fi

arch="$(uname -m)"
[[ "$arch" == "aarch64" ]] || {
  echo "[pi-builder] ERROR: expected aarch64, got $arch." >&2
  exit 1
}
ram_mb="$(awk '/MemAvailable:/ { print int($2 / 1024); exit }' /proc/meminfo)"
swap_mb="$(awk '/SwapTotal:/ { print int($2 / 1024); exit }' /proc/meminfo)"
disk_mb="$(df -Pm / | awk 'NR==2 { print $4 }')"
(( ram_mb >= 2048 )) || echo "[pi-builder] WARNING: less than 2 GiB available RAM ($ram_mb MiB)."
(( swap_mb >= 1024 )) || echo "[pi-builder] WARNING: less than 1 GiB swap ($swap_mb MiB); no swap changes will be made."
(( disk_mb >= 20480 )) || echo "[pi-builder] WARNING: less than 20 GiB free on / ($disk_mb MiB)."

apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install --yes \
  bash ca-certificates coreutils curl debootstrap docker.io dosfstools \
  git grub-efi-amd64-bin grub-pc-bin isolinux live-build mtools \
  python3 qemu-user-static rsync squashfs-tools syslinux-common \
  wget xorriso
systemctl enable --now docker
command -v qemu-system-x86_64 >/dev/null 2>&1 || echo "[pi-builder] WARNING: qemu-system-x86_64 is unavailable; KVM validation is not available."
docker run --rm --platform linux/amd64 debian:trixie uname -m
echo "[pi-builder] amd64 emulation is ready."