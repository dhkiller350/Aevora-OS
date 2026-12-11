#!/usr/bin/env bash
set -Eeuo pipefail

trap 'printf "\n[build-apps] ERROR at line %s\n" "$LINENO" >&2' ERR
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

command -v python3 >/dev/null 2>&1 || { echo "[build-apps] ERROR: python3 is required." >&2; exit 1; }
command -v pnpm >/dev/null 2>&1 || { echo "[build-apps] ERROR: pnpm is required for the existing workspace." >&2; exit 1; }

python3 -m compileall -q services tests
pnpm run typecheck
printf '[build-apps] Python services and existing workspace typechecks passed.\n'