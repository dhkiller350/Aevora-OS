#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

: "${AEVORA_PREVIEW_PORT:=4173}"
: "${AEVORA_SEARCH_PORT:=5050}"
: "${AEVORA_CONFIG_PORT:=5060}"
: "${AEVORA_FILE_PORT:=5070}"
: "${AEVORA_PACKAGE_PORT:=5080}"
: "${AEVORA_SERVER_GATEWAY_PORT:=5090}"
: "${AEVORA_INSTALLER_PORT:=5100}"
: "${AEVORA_TELEMETRY_PORT:=5110}"
: "${AEVORA_NETWORK_PORT:=5120}"
: "${AEVORA_BLUETOOTH_PORT:=5130}"
: "${AEVORA_AUDIO_PORT:=5140}"
: "${AEVORA_SERVER_URL:=http://10.0.0.7:8080}"
: "${AEVORA_CONFIG_DB:=$ROOT/database/aevora-config.db}"
: "${AEVORA_SEARCH_DB:=$ROOT/database/aevora-search.db}"
: "${AEVORA_SCAN_DIRS:=$ROOT/apps:$ROOT/services:$ROOT/server:$ROOT/database:$ROOT/docs:$ROOT/scripts:$ROOT/branding:$ROOT/iso}"
: "${AEVORA_APPLICATION_DIRS:=$ROOT/apps}"
: "${AEVORA_FILE_ROOTS:=$ROOT/apps:$ROOT/services:$ROOT/server:$ROOT/database:$ROOT/docs:$ROOT/scripts:$ROOT/branding:$ROOT/iso}"
: "${AEVORA_PACKAGE_CATALOG:=$ROOT/apps/packages/catalog.json}"
: "${AEVORA_PACKAGE_INSTALL_ROOT:=$ROOT/apps/.installed-packages}"
: "${AEVORA_DEVELOPMENT_MODE:=1}"
: "${AEVORA_ALLOWED_ORIGINS:=http://127.0.0.1:${AEVORA_PREVIEW_PORT},http://localhost:${AEVORA_PREVIEW_PORT}}"

export AEVORA_PREVIEW_PORT AEVORA_SEARCH_PORT AEVORA_CONFIG_PORT AEVORA_FILE_PORT
export AEVORA_PACKAGE_PORT AEVORA_SERVER_GATEWAY_PORT AEVORA_INSTALLER_PORT AEVORA_TELEMETRY_PORT AEVORA_NETWORK_PORT
export AEVORA_BLUETOOTH_PORT AEVORA_AUDIO_PORT
export AEVORA_SERVER_URL AEVORA_CONFIG_DB AEVORA_SEARCH_DB AEVORA_SCAN_DIRS
export AEVORA_APPLICATION_DIRS AEVORA_FILE_ROOTS AEVORA_PACKAGE_CATALOG
export AEVORA_PACKAGE_INSTALL_ROOT AEVORA_DEVELOPMENT_MODE AEVORA_ALLOWED_ORIGINS

run_dir="$ROOT/.run"
mkdir -p "$run_dir"
pids=()
names=()

cleanup() {
  trap - EXIT INT TERM
  for pid in "${pids[@]:-}"; do
    kill "$pid" 2>/dev/null || true
  done
  for pid in "${pids[@]:-}"; do
    wait "$pid" 2>/dev/null || true
  done
  printf '%s\n' '[aevora-start] Services stopped.'
}
trap cleanup EXIT INT TERM

start_process() {
  local name="$1"
  shift
  "$@" >"$run_dir/$name.log" 2>&1 &
  pids+=("$!")
  names+=("$name")
  printf '[aevora-start] %-16s pid=%s log=%s\n' "$name" "${pids[-1]}" "$run_dir/$name.log"
}

start_process config python3 -u services/config/configuration.py
start_process search python3 -u services/search-indexer/search_indexer.py
start_process files python3 -u services/file-manager/file_manager.py
start_process packages python3 -u services/package-manager/installer.py
start_process server-gateway python3 -u services/aevora-server/server_gateway.py
start_process installer python3 -u services/installer/installer.py
start_process telemetry python3 -u services/system-telemetry/telemetry.py
start_process network python3 -u services/network/network_service.py
start_process bluetooth python3 -u services/bluetooth/bluetooth_service.py
start_process audio python3 -u services/audio/audio_service.py
start_process desktop python3 -m http.server "$AEVORA_PREVIEW_PORT" --bind 127.0.0.1 --directory "$ROOT"

printf '%s\n' ''
printf '%s\n' '[aevora-start] Local Aevora services are running.'
printf '%s\n' "  Desktop:   http://127.0.0.1:${AEVORA_PREVIEW_PORT}/apps/desktop/index.html"
printf '%s\n' "  Installer: http://127.0.0.1:${AEVORA_PREVIEW_PORT}/apps/installer/index.html"
printf '%s\n' "  Search:    http://127.0.0.1:${AEVORA_SEARCH_PORT}"
printf '%s\n' "  Settings:  http://127.0.0.1:${AEVORA_CONFIG_PORT}"
printf '%s\n' "  Files:     http://127.0.0.1:${AEVORA_FILE_PORT}"
printf '%s\n' "  App Center:http://127.0.0.1:${AEVORA_PACKAGE_PORT}"
printf '%s\n' "  Pi gateway:http://127.0.0.1:${AEVORA_SERVER_GATEWAY_PORT}/status"
printf '%s\n' "  Telemetry: http://127.0.0.1:${AEVORA_TELEMETRY_PORT}/telemetry"
printf '%s\n' "  Network:   http://127.0.0.1:${AEVORA_NETWORK_PORT}/status"
printf '%s\n' "  Bluetooth: http://127.0.0.1:${AEVORA_BLUETOOTH_PORT}/status"
printf '%s\n' "  Audio:     http://127.0.0.1:${AEVORA_AUDIO_PORT}/status"
printf '%s\n' ''
printf '%s\n' '[aevora-start] Press Ctrl-C to stop all services.'

while true; do
  for index in "${!pids[@]}"; do
    if ! kill -0 "${pids[$index]}" 2>/dev/null; then
      wait "${pids[$index]}" || status=$?
      status="${status:-1}"
      printf '[aevora-start] ERROR: %s exited with status %s. See %s.log.\n' \
        "${names[$index]}" "$status" "$run_dir/${names[$index]}" >&2
      exit "$status"
    fi
  done
  sleep 1
done