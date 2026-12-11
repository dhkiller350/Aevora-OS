#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

printf '%s\n' '[aevora-setup] Preparing Aevora OS development workspace.'

command -v python3 >/dev/null 2>&1 || {
  echo '[aevora-setup] ERROR: python3 is required.' >&2
  exit 1
}
command -v node >/dev/null 2>&1 || {
  echo '[aevora-setup] ERROR: Node.js is required.' >&2
  exit 1
}

if ! command -v pnpm >/dev/null 2>&1; then
  if command -v corepack >/dev/null 2>&1; then
    corepack enable
    corepack prepare pnpm@10.4.1 --activate
  elif command -v npm >/dev/null 2>&1; then
    npm install --global pnpm
  else
    echo '[aevora-setup] ERROR: pnpm, corepack, or npm is required.' >&2
    exit 1
  fi
fi

pnpm install --frozen-lockfile

if [[ ! -f .env && -f .env.example ]]; then
  cp .env.example .env
  printf '%s\n' '[aevora-setup] Created .env from .env.example.'
fi

chmod +x setup.sh start.sh test.sh scripts/*.sh iso/config/hooks/live/*.hook.chroot
python3 -m compileall -q services tests

printf '%s\n' '[aevora-setup] Complete. Run ./start.sh to launch the local Aevora services.'