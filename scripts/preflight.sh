#!/usr/bin/env bash
# Aevora OS build-host preflight.
#
#   scripts/preflight.sh               source checks + complete host checks
#   scripts/preflight.sh --source      source checks only (no root, no network)
#   scripts/preflight.sh --environment host/storage checks before apt installs
#   scripts/preflight.sh --host        complete build-host checks
#
# Build-host checks: Debian 13 (Trixie) host, amd64 architecture, root,
# required packages, disk and inode headroom, writable storage and mount
# capability, dpkg health, Debian repository reachability, and package indexes.
#
# Explicit overrides (each is printed when used):
#   AEVORA_MIN_FREE_GB      required free space in GB (default 40)
#   AEVORA_MIN_FREE_INODES  required free inodes (default 50000)
#   AEVORA_MIRROR           Debian mirror (default http://deb.debian.org/debian)
#   AEVORA_SECURITY_MIRROR  security mirror (default http://security.debian.org/debian-security)
#   AEVORA_HOST_OS_RELEASE  os-release file to inspect (default /etc/os-release)
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODE="${1:-all}"
case "$MODE" in
  all|--host|--source|--environment) ;;
  -h|--help)
    sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'
    exit 0
    ;;
  *)
     echo "[preflight] ERROR: unknown option $MODE (use --environment, --host or --source)." >&2
    exit 2
    ;;
esac

MIN_FREE_GB="${AEVORA_MIN_FREE_GB:-40}"
MIN_FREE_INODES="${AEVORA_MIN_FREE_INODES:-50000}"
MIRROR="${AEVORA_MIRROR:-http://deb.debian.org/debian}"
SECURITY_MIRROR="${AEVORA_SECURITY_MIRROR:-http://security.debian.org/debian-security}"
OS_RELEASE="${AEVORA_HOST_OS_RELEASE:-/etc/os-release}"
HOST_PACKAGES=(
  live-build debootstrap xorriso squashfs-tools mtools dosfstools
  grub-common grub-pc-bin grub-efi-amd64-bin debian-archive-keyring apt-utils
  curl python3 xz-utils util-linux
)
failures=0

say() { printf '[preflight] %s\n' "$*"; }
problem() { printf '[preflight] FAIL: %s\n' "$*" >&2; failures=$((failures + 1)); }

for override in AEVORA_MIN_FREE_GB AEVORA_MIN_FREE_INODES AEVORA_MIRROR AEVORA_SECURITY_MIRROR AEVORA_HOST_OS_RELEASE; do
  if [[ -n "${!override:-}" ]]; then
    say "NOTE: override in effect: $override (value is not printed)."
  fi
done

source_checks() {
  say "Source checks (syntax, local service smoke test, ISO configuration)..."
  if ! python3 "$ROOT/scripts/check-package-list-conflicts.py"; then
    problem "package-list conflict check failed; fix mutually exclusive package selections before running smoke tests."
    return
  fi
  "$ROOT/scripts/build-iso.sh" --preflight-only "$ROOT"
}

environment_checks() {
  say "Build-host and storage checks..."
  local initial_failures="$failures"
  # Host operating system.
  if [[ -r "$OS_RELEASE" ]]; then
    local host_id host_codename
    host_id="$(sed -n 's/^ID=//p' "$OS_RELEASE" | tr -d '"' | head -n 1)"
    host_codename="$(sed -n 's/^VERSION_CODENAME=//p' "$OS_RELEASE" | tr -d '"' | head -n 1)"
    if [[ "$host_id" == debian && "$host_codename" == trixie ]]; then
      say "OK: host is Debian 13 (trixie)."
    else
      problem "unsupported build host '${host_id:-unknown} ${host_codename:-unknown}'. Build on Debian 13 (trixie) amd64 (a VM or a physical machine; containers usually cannot mount the chroot filesystems)."
    fi
  else
    problem "cannot read $OS_RELEASE to identify the build host."
  fi

  # Architecture.
  if command -v dpkg >/dev/null 2>&1; then
    local architecture
    architecture="$(dpkg --print-architecture)"
    if [[ "$architecture" == amd64 ]]; then
      say "OK: host architecture is amd64."
    else
      problem "host architecture is $architecture; Aevora OS 1.0 images are built on amd64 hosts."
    fi
  else
    problem "dpkg is missing; this is not a Debian host."
  fi

  # Root.
  if [[ "$(id -u)" -eq 0 ]]; then
    say "OK: running as root."
  else
    problem "live-build needs root. Run: sudo scripts/build-iso.sh"
  fi

  # Wrong platform or insufficient privilege should stop before any apt or
  # mount operations. These checks are also used before dependency installation.
  if ((failures > initial_failures)); then
    return
  fi

  # Free disk space where iso/build will be created.
  local available_kb required_kb available_inodes
  if ! available_kb="$(df -Pk "$ROOT/iso" | awk 'NR == 2 { print $4 }')"; then
    problem "cannot read free disk space for $ROOT/iso; storage may be unavailable."
    return
  fi
  required_kb=$((MIN_FREE_GB * 1024 * 1024))
  if [[ "$available_kb" =~ ^[0-9]+$ ]] && ((available_kb >= required_kb)); then
    say "OK: $((available_kb / 1024 / 1024)) GB free (need ${MIN_FREE_GB} GB)."
  else
    problem "only $((${available_kb:-0} / 1024 / 1024)) GB free under $ROOT/iso; the build needs at least ${MIN_FREE_GB} GB."
  fi

  if ! available_inodes="$(df -Pi "$ROOT/iso" | awk 'NR == 2 { print $4 }')"; then
    problem "cannot read free inode count for $ROOT/iso; storage may be unavailable."
  elif [[ "$available_inodes" =~ ^[0-9]+$ ]] && ((available_inodes >= MIN_FREE_INODES)); then
    say "OK: $available_inodes free inodes (need $MIN_FREE_INODES)."
  else
    problem "only ${available_inodes:-unknown} free inodes under $ROOT/iso; the build needs at least $MIN_FREE_INODES."
  fi

  # Test an actual write in the workspace without leaving a file behind.
  local write_probe=""
  if write_probe="$(mktemp "$ROOT/iso/.aevora-preflight-write.XXXXXX" 2>/dev/null)" &&
    printf 'aevora preflight\n' > "$write_probe"; then
    rm -f -- "$write_probe"
    say "OK: project filesystem accepts writes."
  else
    [[ -z "$write_probe" ]] || rm -f -- "$write_probe" 2>/dev/null || true
    problem "cannot write to the project filesystem; it may be read-only or damaged. No repair was attempted."
  fi

  # live-build mounts temporary filesystems into its chroot. A small tmpfs
  # probe confirms that this privileged host permits the required mount calls.
  local mount_probe mount_error
  if ! command -v mount >/dev/null 2>&1 || ! command -v umount >/dev/null 2>&1; then
    problem "mount and umount from util-linux are required for live-build chroot mounts."
  else
    mount_probe="$(mktemp -d "$ROOT/iso/.aevora-mount-probe.XXXXXX")"
    mount_error="$(mktemp "${TMPDIR:-/tmp}/aevora-mount-probe.XXXXXX")"
    if mount -t tmpfs -o size=1m,nodev,nosuid tmpfs "$mount_probe" >"$mount_error" 2>&1; then
      if ! touch "$mount_probe/.aevora-probe"; then
        problem "tmpfs mounted but the mount is not writable; check runner filesystem health."
      fi
      if umount "$mount_probe"; then
        rm -f -- "$mount_probe/.aevora-probe"
        rmdir -- "$mount_probe"
        say "OK: privileged tmpfs mount and unmount succeeded."
      else
        problem "could not unmount the temporary preflight mount at $mount_probe; it was left in place for safe manual recovery."
      fi
    else
      problem "live-build cannot mount its chroot filesystems on this host: $(tr '\n' ' ' < "$mount_error" | cut -c1-300)"
      rmdir -- "$mount_probe" 2>/dev/null || true
    fi
    rm -f -- "$mount_error"
  fi

  # Never continue an automatic package install over an interrupted dpkg
  # transaction. The operator must inspect and repair it deliberately.
  local dpkg_audit=""
  if ! dpkg_audit="$(dpkg --audit 2>&1)"; then
    problem "dpkg --audit failed; inspect package-manager health before continuing."
  elif [[ -n "$dpkg_audit" ]]; then
    problem "dpkg reports an interrupted or incomplete package installation; inspect it before running apt or live-build: ${dpkg_audit//$'\n'/; }"
  else
    say "OK: dpkg reports no interrupted package installation."
  fi

  local cpu_count memory_kb
  cpu_count="$(nproc 2>/dev/null || printf 'unknown')"
  memory_kb="$(awk '/^MemTotal:/ {print $2}' /proc/meminfo 2>/dev/null || true)"
  say "Worker resources: ${cpu_count} CPU(s), $(( ${memory_kb:-0} / 1024 )) MiB RAM."
  if [[ "$cpu_count" =~ ^[0-9]+$ ]] && ((cpu_count < 4)); then
    say "NOTE: fewer than 4 CPUs; the build may take longer than recommended."
  fi
  if [[ "$memory_kb" =~ ^[0-9]+$ ]] && ((memory_kb < 8 * 1024 * 1024)); then
    say "NOTE: less than 8 GiB RAM; the build may be slower or fail under memory pressure."
  fi
}

host_dependency_checks() {
  say "Build dependency and repository checks..."
  if ! python3 "$ROOT/scripts/check-package-list-conflicts.py"; then
    problem "package-list conflict check failed; refusing the ISO build before repository and package checks."
    return
  fi

  local missing=() package
  for package in "${HOST_PACKAGES[@]}"; do
    dpkg -s "$package" >/dev/null 2>&1 || missing+=("$package")
  done
  if ((${#missing[@]})); then
    problem "missing build packages: ${missing[*]}. Run: sudo scripts/install-dependencies.sh --build"
  else
    say "OK: build packages are installed."
  fi

  # Repository reachability and package availability.
  if ! command -v curl >/dev/null 2>&1 || ! command -v xz >/dev/null 2>&1; then
    problem "curl and xz are required to check the Debian repositories."
    return
  fi
  local cache suite url
  cache="$(mktemp -d "${TMPDIR:-/tmp}/aevora-preflight.XXXXXX")"
  # shellcheck disable=SC2064
  trap "rm -rf -- '$cache'" RETURN
  local repositories=(
    "$MIRROR trixie"
    "$MIRROR trixie-updates"
    "$SECURITY_MIRROR trixie-security"
  )
  local entry base reachable=1
  for entry in "${repositories[@]}"; do
    base="${entry% *}"
    suite="${entry#* }"
    url="$base/dists/$suite/InRelease"
    if curl -fsSL --retry 2 --max-time 60 -o "$cache/$suite.InRelease" "$url"; then
      say "OK: reached $url"
    else
      problem "cannot download $url. Check network access, proxy settings or AEVORA_MIRROR."
      reachable=0
    fi
  done
  ((reachable)) || return 0

  local area index
  : > "$cache/names"
  for entry in "${repositories[@]}"; do
    base="${entry% *}"
    suite="${entry#* }"
    for area in main contrib non-free-firmware; do
      index="$base/dists/$suite/$area/binary-amd64/Packages.xz"
      if curl -fsSL --retry 2 --max-time 300 -o "$cache/Packages.xz" "$index"; then
        xz -dc "$cache/Packages.xz" | sed -n 's/^Package: //p' >> "$cache/names" ||
          problem "corrupt package index $index"
      elif [[ "$suite" == trixie ]]; then
        problem "cannot download package index $index"
      fi
    done
  done
  sort -u -o "$cache/names" "$cache/names"

  local list unknown=()
  for list in "$ROOT"/iso/config/package-lists/*.list.chroot "$ROOT"/iso/config/package-lists/*.list.binary; do
    [[ -e "$list" ]] || continue
    while IFS= read -r package; do
      package="${package%%#*}"
      package="${package//[[:space:]]/}"
      [[ -n "$package" ]] || continue
      grep -qxF -- "$package" "$cache/names" || unknown+=("$package (${list##*/})")
    done < "$list"
  done
  if ((${#unknown[@]})); then
    problem "packages not found in Debian Trixie amd64: ${unknown[*]}"
  else
    say "OK: every image package exists in the Debian Trixie amd64 indexes."
  fi
}

if [[ "$MODE" == all || "$MODE" == --source ]]; then
  source_checks
fi
if [[ "$MODE" == all || "$MODE" == --host || "$MODE" == --environment ]]; then
  host_failure_count="$failures"
  environment_checks
  if [[ "$MODE" != --environment && "$failures" -eq "$host_failure_count" ]]; then
    host_dependency_checks
  fi
fi

if ((failures)); then
  say "$failures problem(s) found; the ISO build will not start."
  exit 1
fi
say "Preflight passed."
