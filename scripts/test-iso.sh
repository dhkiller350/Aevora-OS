#!/usr/bin/env bash
# Boot-test an Aevora OS ISO in QEMU and record what actually ran.
#
#   scripts/test-iso.sh [MODE] [ISO]
#
# Automated modes (pass/fail decided from the serial console):
#   bios     Legacy BIOS (SeaBIOS) boots the ISO and reaches the Aevora GRUB menu
#   uefi     UEFI (OVMF) boots the ISO and reaches the Aevora GRUB menu
#   smoke    the live system boots to a login prompt (kernel + initrd from the
#            ISO, serial console, root file system from the ISO)
#   all      bios + uefi + smoke (default)
# Interactive modes (a window opens; you record the result):
#   live     Try Aevora OS on the graphical desktop
#   install  install to a blank 25 GB virtual disk with Calamares
#   disk     boot the installed virtual disk
# Add FIRMWARE=uefi to live/install/disk for UEFI (default bios).
#
# Every run writes iso/logs/test-<UTC time>/results.txt plus serial logs. A
# result is PASS or FAIL only when the check ran; everything else is NOT RUN.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODE="${1:-all}"
ISO="${2:-$ROOT/iso/dist/Aevora-OS-1.0-amd64.iso}"
MEMORY="${QEMU_MEMORY:-4096}"
CPUS="${QEMU_CPUS:-2}"
TIMEOUT="${AEVORA_TEST_TIMEOUT:-600}"
FIRMWARE="${FIRMWARE:-bios}"
DISK="${AEVORA_TEST_DISK:-$ROOT/iso/logs/aevora-test-disk.qcow2}"
OVMF_CODE="${OVMF_CODE:-/usr/share/OVMF/OVMF_CODE_4M.fd}"
OVMF_VARS_TEMPLATE="${OVMF_VARS:-/usr/share/OVMF/OVMF_VARS_4M.fd}"
RUN_DIR="$ROOT/iso/logs/test-$(date -u +%Y%m%dT%H%M%SZ)-$$"
RESULTS="$RUN_DIR/results.txt"
QEMU_PID=""

die() { printf '[test-iso] ERROR: %s\n' "$*" >&2; exit 1; }
cleanup() { [[ -z "$QEMU_PID" ]] || kill "$QEMU_PID" 2>/dev/null || true; }
trap cleanup EXIT

case "$MODE" in
  bios|uefi|smoke|all|live|install|disk) ;;
  -h|--help) sed -n '2,21p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  *) die "unknown mode '$MODE' (bios, uefi, smoke, all, live, install, disk)." ;;
esac
command -v qemu-system-x86_64 >/dev/null 2>&1 || die "qemu-system-x86_64 is required (sudo scripts/install-dependencies.sh)."
if [[ "$MODE" != disk ]]; then
  [[ -s "$ISO" ]] || die "ISO not found: $ISO (build it with sudo scripts/build-iso.sh)."
fi

mkdir -p "$RUN_DIR"
{
  printf 'Aevora OS QEMU test run\n'
  printf 'Started (UTC): %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  printf 'ISO: %s\n' "$ISO"
  [[ ! -s "$ISO" ]] || printf 'ISO SHA256: %s\n' "$(sha256sum "$ISO" | cut -d ' ' -f 1)"
  printf 'QEMU: %s\n' "$(qemu-system-x86_64 --version | head -n 1)"
} > "$RESULTS"

ACCEL=(-machine q35)
if [[ -r /dev/kvm && -w /dev/kvm ]]; then
  ACCEL=(-machine "q35,accel=kvm" -cpu host)
  printf 'Acceleration: KVM\n' >> "$RESULTS"
else
  printf '[test-iso] NOTE: /dev/kvm is unavailable; using slow software emulation (TCG).\n'
  printf 'Acceleration: TCG (no KVM)\n' >> "$RESULTS"
  TIMEOUT="${AEVORA_TEST_TIMEOUT:-1800}"
fi
printf '\n' >> "$RESULTS"

record() {
  printf '%-8s %s\n' "$1" "$2" | tee -a "$RESULTS"
}

uefi_firmware() {
  [[ -r "$OVMF_CODE" && -r "$OVMF_VARS_TEMPLATE" ]] ||
    die "OVMF firmware not found ($OVMF_CODE); install the ovmf package."
  local vars="$RUN_DIR/OVMF_VARS.fd"
  cp -- "$OVMF_VARS_TEMPLATE" "$vars"
  printf '%s\n' \
    -drive "if=pflash,format=raw,unit=0,readonly=on,file=$OVMF_CODE" \
    -drive "if=pflash,format=raw,unit=1,file=$vars"
}

# Start QEMU headless with the serial console in a log, wait for a pattern.
wait_for_serial() {
  local name="$1" pattern="$2"
  shift 2
  local log="$RUN_DIR/$name-serial.log"
  : > "$log"
  qemu-system-x86_64 "${ACCEL[@]}" -m "$MEMORY" -smp "$CPUS" \
    -display none -monitor none -no-reboot \
    -serial "file:$log" "$@" > "$RUN_DIR/$name-qemu.log" 2>&1 &
  QEMU_PID=$!
  local waited=0
  while ((waited < TIMEOUT)); do
    if grep -aq -- "$pattern" "$log"; then
      kill "$QEMU_PID" 2>/dev/null || true
      wait "$QEMU_PID" 2>/dev/null || true
      QEMU_PID=""
      return 0
    fi
    if ! kill -0 "$QEMU_PID" 2>/dev/null; then
      QEMU_PID=""
      return 1
    fi
    sleep 2
    waited=$((waited + 2))
  done
  kill "$QEMU_PID" 2>/dev/null || true
  wait "$QEMU_PID" 2>/dev/null || true
  QEMU_PID=""
  return 1
}

test_menu() {
  local firmware="$1" extra=()
  if [[ "$firmware" == uefi ]]; then
    mapfile -t extra < <(uefi_firmware)
  fi
  printf '[test-iso] %s: waiting for the Aevora GRUB menu...\n' "$firmware"
  if wait_for_serial "$firmware-menu" "Try Aevora OS" "${extra[@]}" -cdrom "$ISO" -boot d; then
    record PASS "$firmware firmware booted the ISO and showed the Aevora GRUB menu"
  else
    record FAIL "$firmware firmware did not reach the Aevora GRUB menu (see $RUN_DIR/$firmware-menu-serial.log)"
  fi
}

test_smoke() {
  command -v xorriso >/dev/null 2>&1 || { record "NOT RUN" "live boot smoke test (xorriso missing)"; return; }
  local kernel="$RUN_DIR/vmlinuz" initrd="$RUN_DIR/initrd.img"
  if ! xorriso -indev "$ISO" -osirrox on -extract /live/vmlinuz "$kernel" -extract /live/initrd.img "$initrd" >/dev/null 2>&1; then
    record FAIL "live boot smoke test: could not extract /live/vmlinuz and /live/initrd.img"
    return
  fi
  printf '[test-iso] smoke: booting the live system to a login prompt (up to %s s)...\n' "$TIMEOUT"
  if wait_for_serial smoke "login:" -cdrom "$ISO" -kernel "$kernel" -initrd "$initrd" \
    -append "boot=live components console=ttyS0,115200 systemd.show_status=1"; then
    record PASS "live system booted to a login prompt"
  else
    record FAIL "live system did not reach a login prompt (see $RUN_DIR/smoke-serial.log)"
  fi
}

interactive() {
  local what="$1" extra=()
  shift
  if [[ "$FIRMWARE" == uefi ]]; then
    mapfile -t extra < <(uefi_firmware)
  fi
  printf '[test-iso] Opening QEMU for: %s (%s). Close the window when finished.\n' "$what" "$FIRMWARE"
  qemu-system-x86_64 "${ACCEL[@]}" -m "$MEMORY" -smp "$CPUS" -vga virtio \
    -device virtio-tablet -nic user,model=virtio-net-pci "${extra[@]}" "$@" \
    > "$RUN_DIR/$MODE-qemu.log" 2>&1 || true
  local answer=""
  if [[ -t 0 ]]; then
    read -r -p "[test-iso] Did '$what' work? [pass/fail/skip] " answer
  fi
  case "$answer" in
    pass|PASS) record PASS "$what ($FIRMWARE, checked by tester)" ;;
    fail|FAIL)
      local notes=""
      read -r -p "[test-iso] What failed? " notes
      record FAIL "$what ($FIRMWARE, checked by tester): $notes"
      ;;
    *) record "NOT RUN" "$what ($FIRMWARE): no result recorded" ;;
  esac
}

case "$MODE" in
  bios) test_menu bios ;;
  uefi) test_menu uefi ;;
  smoke) test_smoke ;;
  all) test_menu bios; test_menu uefi; test_smoke ;;
  live) interactive "Try Aevora OS live desktop" -cdrom "$ISO" -boot d ;;
  install)
    command -v qemu-img >/dev/null 2>&1 || die "qemu-img is required (qemu-utils)."
    if [[ -e "$DISK" ]]; then
      die "$DISK already exists; delete it or set AEVORA_TEST_DISK to start a fresh install test."
    fi
    qemu-img create -f qcow2 "$DISK" 25G >/dev/null
    printf 'Test disk: %s\n' "$DISK" >> "$RESULTS"
    interactive "Install Aevora OS with Calamares to a blank disk" \
      -drive "file=$DISK,format=qcow2,if=virtio" -cdrom "$ISO" -boot d
    ;;
  disk)
    [[ -s "$DISK" ]] || die "no installed test disk at $DISK; run the install mode first."
    interactive "Boot the installed Aevora OS disk" -drive "file=$DISK,format=qcow2,if=virtio" -boot c
    ;;
esac

printf '[test-iso] Results: %s\n' "$RESULTS"
if grep -q '^FAIL' "$RESULTS"; then
  exit 1
fi
