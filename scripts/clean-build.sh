#!/usr/bin/env bash
# Remove Aevora OS build state.
#
#   sudo scripts/clean-build.sh          remove iso/build (live-build work tree)
#   sudo scripts/clean-build.sh --all    also remove iso/dist release outputs
#
# Build logs in iso/logs are kept. Filesystems left mounted inside iso/build
# are unmounted normally; a busy mount is never lazily detached or deleted.
set -Eeuo pipefail

trap 'printf "\n[clean-build] ERROR at line %s\n" "$LINENO" >&2' ERR
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="$ROOT/iso/build"
LOCK_FILE="$ROOT/iso/.aevora-build.lock"
ALL=0
case "${1:-}" in
  "") ;;
  --all) ALL=1 ;;
  *) echo "[clean-build] ERROR: unknown option $1 (use --all)." >&2; exit 2 ;;
esac

[[ "$(id -u)" -eq 0 ]] || {
  echo "[clean-build] ERROR: run with sudo so mounts and owned build files can be checked safely." >&2
  exit 1
}
command -v flock >/dev/null 2>&1 || {
  echo "[clean-build] ERROR: flock from util-linux is required." >&2
  exit 1
}
if ! mkdir -p "$ROOT/iso" || ! ( : > "$LOCK_FILE" ); then
  echo "[clean-build] ERROR: cannot create the build lock; check filesystem state and permissions." >&2
  exit 1
fi
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  echo "[clean-build] ERROR: an Aevora build or cleanup is active; nothing was changed." >&2
  exit 1
fi

mounts_below() {
  [[ -r /proc/mounts ]] || return 0
  awk -v dir="$BUILD_DIR" '$2 == dir || index($2, dir "/") == 1 { print $2 }' /proc/mounts | sort -r
}

if [[ -n "$(mounts_below)" ]]; then
  while IFS= read -r mount_point; do
    printf '[clean-build] Unmounting %s\n' "$mount_point"
    if ! umount "$mount_point"; then
      echo "[clean-build] ERROR: normal unmount failed for $mount_point; it was not force-detached and no build data was deleted." >&2
      exit 1
    fi
  done < <(mounts_below)
fi
if [[ -n "$(mounts_below)" ]]; then
  echo "[clean-build] ERROR: filesystems are still mounted below $BUILD_DIR; nothing was deleted." >&2
  exit 1
fi

if [[ -d "$BUILD_DIR" ]]; then
  rm -rf -- "$BUILD_DIR"
  printf '[clean-build] Removed %s\n' "$BUILD_DIR"
fi
if ((ALL)); then
  if [[ -d "$ROOT/iso/dist" ]]; then
    find "$ROOT/iso/dist" -maxdepth 1 -type f \
      \( -name 'Aevora-OS-*-amd64.iso' -o -name 'SHA256SUMS' -o \
         -name 'SHA256SUMS.asc' -o -name '*.build-info.txt' -o \
         -name '*.build.log' \) -print -delete
  fi
  printf '[clean-build] Removed recognized Aevora release outputs; other files were kept.\n'
fi
printf '[clean-build] Done. Build logs are kept in %s\n' "$ROOT/iso/logs"
