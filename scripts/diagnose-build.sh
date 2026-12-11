#!/usr/bin/env bash
# Collect read-only host and Aevora build diagnostics without repairing storage.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUTPUT_DIR=""

usage() {
  cat <<'EOF'
Usage: scripts/diagnose-build.sh [--output-dir DIRECTORY]

Prints host, filesystem, inode, mount, dpkg, and recent Aevora build-log
metadata. With --output-dir, also saves the report there. It does not dump
environment variables, read log contents, remount filesystems, run fsck, or
delete build data.
EOF
}

while (($#)); do
  case "$1" in
    --output-dir)
      (($# >= 2)) || { echo "[diagnose-build] ERROR: --output-dir needs a directory." >&2; exit 2; }
      OUTPUT_DIR="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "[diagnose-build] ERROR: unknown option: $1" >&2
      exit 2
      ;;
  esac
done

if [[ -n "$OUTPUT_DIR" ]]; then
  mkdir -p -- "$OUTPUT_DIR"
  report="$OUTPUT_DIR/aevora-build-diagnostics-$(date -u +%Y%m%dT%H%M%SZ).txt"
  exec > >(tee "$report") 2>&1
  printf '[diagnose-build] Saved report: %s\n' "$report"
fi

section() { printf '\n--- %s ---\n' "$1"; }
run_read_only() {
  local description="$1"
  shift
  printf '[diagnose-build] %s\n' "$description"
  if command -v "$1" >/dev/null 2>&1; then
    "$@" || printf '[diagnose-build] NOTE: command failed: %s\n' "$1"
  else
    printf '[diagnose-build] NOTE: command is unavailable: %s\n' "$1"
  fi
}

section "Run"
printf 'UTC time: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
printf 'Project directory: %s\n' "$ROOT"
printf 'Current user: %s\n' "$(id -un 2>/dev/null || printf 'unknown')"

section "Operating system and hardware"
if [[ -r /etc/os-release ]]; then
  sed -n -e 's/^PRETTY_NAME=/OS=/p' -e 's/^VERSION_CODENAME=/Codename=/p' /etc/os-release
fi
run_read_only "Kernel:" uname -a
run_read_only "Processor architecture:" dpkg --print-architecture
run_read_only "CPU count:" nproc
run_read_only "Memory:" free -h

section "Storage capacity and filesystem state"
run_read_only "ISO filesystem space:" df -hT -- "$ROOT/iso"
run_read_only "ISO filesystem inodes:" df -Pi -- "$ROOT/iso"
if command -v findmnt >/dev/null 2>&1; then
  findmnt -T "$ROOT/iso" -n -o TARGET,FSTYPE,OPTIONS ||
    printf '[diagnose-build] NOTE: findmnt could not identify the ISO filesystem.\n'
fi

section "Aevora build mounts"
if [[ -d "$ROOT/iso/build" ]] && command -v findmnt >/dev/null 2>&1; then
  findmnt -R "$ROOT/iso/build" -n -o TARGET,FSTYPE,OPTIONS ||
    printf 'No mounted filesystems found below iso/build.\n'
else
  printf 'iso/build does not exist or findmnt is unavailable.\n'
fi

section "Interrupted package installation"
run_read_only "dpkg audit:" dpkg --audit

section "Recent Aevora build logs"
if [[ -d "$ROOT/iso/logs" ]]; then
  find "$ROOT/iso/logs" -maxdepth 3 -type f \
    \( -name 'lb-build.log' -o -name '*.build.log' -o -name 'results.txt' \) \
    -printf '%TY-%Tm-%TdT%TH:%TM:%TSZ %s bytes %p\n' 2>/dev/null |
    sort -r | head -n 30
else
  printf 'No iso/logs directory exists.\n'
fi

printf '\n[diagnose-build] Diagnostics complete. No filesystem repair or cleanup was attempted.\n'
