#!/usr/bin/env bash
# Verify an Aevora OS ISO without booting it.
#
#   scripts/verify-iso.sh [ISO]               checksum + structure
#   scripts/verify-iso.sh --structure ISO     structure only (used by build-iso.sh)
#
# Structure checks: live kernel, initrd and squashfs are present; the El Torito
# catalog contains both a BIOS and a UEFI boot image; the EFI loader exists;
# and the GRUB menu offers the Aevora entries. Booting is tested separately by
# scripts/test-iso.sh.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CHECK_SUM=1
if [[ "${1:-}" == --structure ]]; then
  CHECK_SUM=0
  shift
fi
ISO="${1:-$ROOT/iso/dist/Aevora-OS-1.0-amd64.iso}"

fail() { printf '[verify-iso] FAIL: %s\n' "$*" >&2; exit 1; }
ok() { printf '[verify-iso] OK: %s\n' "$*"; }

[[ -s "$ISO" ]] || fail "ISO not found or empty: $ISO"
command -v xorriso >/dev/null 2>&1 || fail "xorriso is required (sudo apt install xorriso)."

if ((CHECK_SUM)); then
  sums="$(dirname "$ISO")/SHA256SUMS"
  [[ -s "$sums" ]] || fail "SHA256SUMS not found next to the ISO."
  (cd "$(dirname "$ISO")" && sha256sum --ignore-missing -c SHA256SUMS) ||
    fail "SHA-256 checksum mismatch."
  grep -q " $(basename "$ISO")\$" "$sums" || grep -q "\*$(basename "$ISO")\$" "$sums" ||
    fail "SHA256SUMS has no entry for $(basename "$ISO")."
  ok "SHA-256 checksum matches."
  if [[ -s "$sums.asc" ]] && command -v gpg >/dev/null 2>&1; then
    gpg --verify "$sums.asc" "$sums" || fail "release signature does not verify."
    ok "release signature verifies."
  fi
fi

listing="$(xorriso -indev "$ISO" -find / -type f 2>/dev/null)" ||
  fail "xorriso cannot read the ISO file system."
for required in /live/vmlinuz /live/initrd.img /live/filesystem.squashfs /EFI/boot/bootx64.efi /boot/grub/grub.cfg; do
  grep -qxF -- "'$required'" <<<"$listing" || grep -qxF -- "$required" <<<"$listing" ||
    fail "ISO is missing $required"
done
ok "live kernel, initrd, root file system and EFI loader are present."

boot_report="$(xorriso -indev "$ISO" -report_el_torito plain 2>/dev/null)" ||
  fail "xorriso cannot read the El Torito boot catalog."
grep -Eq 'El Torito boot img.*BIOS' <<<"$boot_report" ||
  fail "no Legacy BIOS boot image in the El Torito catalog."
grep -Eq 'El Torito boot img.*UEFI' <<<"$boot_report" ||
  fail "no UEFI boot image in the El Torito catalog."
ok "El Torito catalog has BIOS and UEFI boot images."

menu="$(mktemp "${TMPDIR:-/tmp}/aevora-grub.XXXXXX")"
trap 'rm -f -- "$menu"' EXIT
xorriso -indev "$ISO" -osirrox on -extract /boot/grub/grub.cfg "$menu" >/dev/null 2>&1 ||
  fail "ISO is missing boot menu /boot/grub/grub.cfg"
for label in "Try Aevora OS" "Install Aevora OS" "Hardware Test" "Advanced Options"; do
  grep -Fq "\"$label\"" "$menu" || fail "GRUB menu has no \"$label\" entry."
done
ok "GRUB menu offers Try, Install, Hardware Test and Advanced Options."
printf '[verify-iso] Structure verified: %s\n' "$ISO"
