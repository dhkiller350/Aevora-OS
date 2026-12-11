#!/usr/bin/env bash
set -Eeuo pipefail

trap 'printf "\n[setup-build-machine] ERROR at line %s\n" "$LINENO" >&2' ERR

required=(bash git python3 sqlite3)
optional=(pnpm lb xorriso debootstrap gnupg qemu-system-x86_64)
missing=()
for command_name in "${required[@]}"; do
  command -v "$command_name" >/dev/null 2>&1 || missing+=("$command_name")
done
if ((${#missing[@]})); then
  printf '[setup-build-machine] Missing required dependencies: %s\n' "${missing[*]}" >&2
  printf '[setup-build-machine] Install them with your Debian/Ubuntu package manager, then rerun this script.\n' >&2
  exit 1
fi
printf '[setup-build-machine] Required dependencies are present.\n'
for command_name in "${optional[@]}"; do
  if command -v "$command_name" >/dev/null 2>&1; then
    printf '  [ok] %s\n' "$command_name"
  else
    printf '  [note] %s is not installed yet\n' "$command_name"
  fi
done
printf '[setup-build-machine] No packages were installed automatically. This script is safe to run during setup checks.\n'