#!/usr/bin/env bash
# Compatibility wrapper: opens the ISO in QEMU on the graphical live desktop.
# Use scripts/test-iso.sh for automated BIOS, UEFI and boot smoke tests.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec "$ROOT/scripts/test-iso.sh" live "${1:-$ROOT/iso/dist/Aevora-OS-1.0-amd64.iso}"
