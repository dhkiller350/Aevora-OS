#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "$(uname -m)" != "aarch64" ]]; then
  echo "[pi-builder] ERROR: this wrapper is intended for a 64-bit Raspberry Pi host." >&2
  exit 1
fi
command -v docker >/dev/null 2>&1 || {
  echo "[pi-builder] ERROR: Docker is required. Run scripts/setup-pi-builder.sh first." >&2
  exit 1
}
[[ -f "$ROOT/scripts/build-iso.sh" ]] || {
  echo "[pi-builder] ERROR: repository root is incomplete." >&2
  exit 1
}

docker run --rm --privileged --platform linux/amd64 \
  --volume "$ROOT:/workspace" \
  --workdir /workspace \
  --env SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-}" \
  debian:trixie \
  bash -ceu '
    export DEBIAN_FRONTEND=noninteractive
    apt-get update
    apt-get install --yes --no-install-recommends \
      bash ca-certificates coreutils curl debootstrap dosfstools git \
      grub-efi-amd64-bin grub-pc-bin isolinux live-build mtools python3 \
      rsync squashfs-tools syslinux-common tar wget xorriso
    scripts/build-iso.sh "$@"
  ' bash "$@"