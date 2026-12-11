#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

printf '%s\n' '[aevora-test] Python compilation and host tests'
python3 -m compileall -q services tests
python3 -m unittest discover -s tests -p 'test_*.py' -v

printf '%s\n' '[aevora-test] Workspace typechecks'
if command -v pnpm >/dev/null 2>&1; then
  pnpm run typecheck
else
  echo '[aevora-test] WARNING: pnpm unavailable; skipped TypeScript checks.' >&2
fi

printf '%s\n' '[aevora-test] Shell syntax and lint'
bash -n setup.sh start.sh test.sh scripts/*.sh
if command -v shellcheck >/dev/null 2>&1; then
  bash scripts/lint-shell.sh
else
  echo '[aevora-test] WARNING: shellcheck unavailable; skipped ShellCheck.' >&2
fi

printf '%s\n' '[aevora-test] Starting local services for health checks'
command -v curl >/dev/null 2>&1 || {
  echo '[aevora-test] ERROR: curl is required for health checks.' >&2
  exit 1
}
export NO_PROXY="${NO_PROXY:+${NO_PROXY},}localhost,127.0.0.1,::1"
export no_proxy="${no_proxy:+${no_proxy},}localhost,127.0.0.1,::1"
log_file="$(mktemp "${TMPDIR:-/tmp}/aevora-test.XXXXXX.log")"
state_dir="$(mktemp -d "${TMPDIR:-/tmp}/aevora-test-state.XXXXXX")"
cleanup() {
  if [[ -n "${start_pid:-}" ]]; then
    kill "$start_pid" 2>/dev/null || true
    wait "$start_pid" 2>/dev/null || true
  fi
  rm -f "$log_file"
  rm -rf "$state_dir"
}
trap cleanup EXIT

AEVORA_CONFIG_DB="$state_dir/config.db" \
AEVORA_SEARCH_DB="$state_dir/search.db" \
AEVORA_PACKAGE_INSTALL_ROOT="$state_dir/installed-packages" \
./start.sh >"$log_file" 2>&1 &
start_pid=$!

startup_deadline=$((SECONDS + 60))
wait_for_url() {
  local url="$1"
  until curl --noproxy '*' --connect-timeout 2 --max-time 3 -fsS "$url" >/dev/null 2>&1; do
    if ((SECONDS >= startup_deadline)); then
      echo "[aevora-test] ERROR: timed out after 60 seconds waiting for $url" >&2
      echo '[aevora-test] Service startup log follows:' >&2
      cat "$log_file" >&2
      if [[ -d "$ROOT/.run" ]]; then
        for service_log in "$ROOT"/.run/*.log; do
          [[ -s "$service_log" ]] || continue
          printf '\n--- %s ---\n' "${service_log##*/}" >&2
          tail -n 40 "$service_log" >&2
        done
      fi
      exit 1
    fi
    sleep 0.5
  done
}

wait_for_url http://127.0.0.1:4173/apps/desktop/index.html
wait_for_url http://127.0.0.1:5050/health
wait_for_url http://127.0.0.1:5060/health
wait_for_url http://127.0.0.1:5070/health
wait_for_url http://127.0.0.1:5080/packages
wait_for_url http://127.0.0.1:5090/status
wait_for_url http://127.0.0.1:5100/status
wait_for_url http://127.0.0.1:5110/telemetry
printf '%s\n' '[aevora-test] All local health checks passed.'