#!/usr/bin/env bash
# Install build dependencies, run the guarded ISO build, and verify its output.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROFILE="${AEVORA_PROFILE:-minimal}"
SOURCE_VERSION=""
if [[ -r "$ROOT/version.json" ]]; then
  while IFS= read -r version_line; do
    if [[ "$version_line" =~ \"version\"[[:space:]]*:[[:space:]]*\"([^\"]+)\" ]]; then
      SOURCE_VERSION="${BASH_REMATCH[1]}"
      break
    fi
  done < "$ROOT/version.json"
fi
VERSION="${AEVORA_PRODUCT_VERSION:-$SOURCE_VERSION}"
INSTALL_DEPENDENCIES=1
BUILD_STARTED=0

usage() {
  cat <<'EOF'
Usage: sudo scripts/build-all.sh [--profile minimal|full] [--version X.Y[.Z[.N]]] [--skip-dependencies]

Checks the build host and storage, installs build tools, runs the complete
preflight, builds the selected ISO edition, and verifies the ISO and checksum.
The build never repairs filesystems or deletes paths outside Aevora's ISO
build/output directories.
EOF
}

fail() {
  printf '[build-all] ERROR: %s\n' "$*" >&2
  exit 2
}

while (($#)); do
  case "$1" in
    --profile)
      (($# >= 2)) || fail "--profile requires minimal or full."
      PROFILE="$2"
      shift 2
      ;;
    --version)
      (($# >= 2)) || fail "--version requires a product version."
      VERSION="$2"
      shift 2
      ;;
    --skip-dependencies)
      INSTALL_DEPENDENCIES=0
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      fail "unknown option: $1"
      ;;
  esac
done

[[ "$PROFILE" == minimal || "$PROFILE" == full ]] ||
  fail "profile must be minimal or full."
[[ -n "$VERSION" && "$VERSION" =~ ^[0-9]+(\.[0-9]+){1,3}$ ]] || {
  fail "version must contain two to four numeric segments, such as 1.0 or 9.0.0.1."
}
(( ${#VERSION} <= 20 )) || fail "version must be at most 20 characters."
[[ "$(id -u)" -eq 0 ]] || {
  printf '[build-all] ERROR: run with sudo: sudo %s %s\n' "$0" "${*:-}" >&2
  exit 1
}

cd "$ROOT"
printf '[build-all] Edition: %s\n' "$PROFILE"
printf '[build-all] Version: %s\n' "$VERSION"
printf '[build-all] Checking Debian host, writable storage, free space, inodes, mounts, and dpkg state...\n'
"$ROOT/scripts/preflight.sh" --environment

export AEVORA_PROFILE="$PROFILE"
export AEVORA_PRODUCT_VERSION="$VERSION"

on_error() {
  local status=$?
  trap - ERR
  if ((BUILD_STARTED)); then
    rm -f -- \
      "$ROOT/iso/dist/Aevora-OS-${VERSION}-amd64.iso" \
      "$ROOT/iso/dist/SHA256SUMS" \
      "$ROOT/iso/dist/SHA256SUMS.asc" \
      "$ROOT/iso/dist/Aevora-OS-${VERSION}-amd64.build-info.txt" \
      "$ROOT/iso/dist/Aevora-OS-${VERSION}-amd64.build.log" ||
      printf '[build-all] WARNING: could not remove incomplete release outputs; inspect the filesystem before reuse.\n' >&2
  fi
  printf '[build-all] Build failed; collecting read-only diagnostics.\n' >&2
  "$ROOT/scripts/diagnose-build.sh" >&2 || true
  exit "$status"
}
trap on_error ERR

if ((INSTALL_DEPENDENCIES)); then
  printf '[build-all] Installing the Debian live-build toolchain...\n'
  "$ROOT/scripts/install-dependencies.sh" --build
fi

BUILD_STARTED=1
"$ROOT/scripts/build-iso.sh"
"$ROOT/scripts/verify-iso.sh" "$ROOT/iso/dist/Aevora-OS-${VERSION}-amd64.iso"
trap - ERR
printf '[build-all] Build and checksum/structure verification completed.\n'
printf '[build-all] ISO: %s\n' "$ROOT/iso/dist/Aevora-OS-${VERSION}-amd64.iso"
