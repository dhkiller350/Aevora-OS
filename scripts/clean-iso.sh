#!/usr/bin/env bash
set -Eeuo pipefail

trap 'printf "\n[clean-iso] ERROR at line %s\n" "$LINENO" >&2' ERR
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGETS=("$ROOT/iso/build" "$ROOT/iso/dist")
if [[ "${FORCE:-0}" != "1" ]]; then
  read -r -p "[clean-iso] Remove generated ISO build output? [y/N] " answer
  [[ "$answer" == "y" || "$answer" == "Y" ]] || { echo "[clean-iso] Cancelled."; exit 0; }
fi
for target in "${TARGETS[@]}"; do
  case "$target" in "$ROOT/iso/"*) rm -rf -- "$target" ;; *) echo "[clean-iso] Refusing unsafe path: $target" >&2; exit 1 ;; esac
done
printf '[clean-iso] Generated ISO output removed.\n'