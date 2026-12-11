#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

DIST_DIR="$ROOT/iso/dist"
SOURCE_VERSION=""
if [[ -r "$ROOT/version.json" ]]; then
  while IFS= read -r version_line; do
    if [[ "$version_line" =~ \"version\"[[:space:]]*:[[:space:]]*\"([^\"]+)\" ]]; then
      SOURCE_VERSION="${BASH_REMATCH[1]}"
      break
    fi
  done < "$ROOT/version.json"
fi
PRODUCT_VERSION="${AEVORA_PRODUCT_VERSION:-$SOURCE_VERSION}"
if [[ -z "$SOURCE_VERSION" || ! "$SOURCE_VERSION" =~ ^[0-9]+(\.[0-9]+){1,3}$ ]]; then
  echo "[build-iso] ERROR: version.json must contain a product version with two to four numeric segments." >&2
  exit 2
fi
if [[ ! "$PRODUCT_VERSION" =~ ^[0-9]+(\.[0-9]+){1,3}$ || ${#PRODUCT_VERSION} -gt 20 ]]; then
  echo "[build-iso] ERROR: AEVORA_PRODUCT_VERSION must contain two to four numeric segments and be at most 20 characters." >&2
  exit 2
fi
ISO_STEM="Aevora-OS-${PRODUCT_VERSION}-amd64"
ISO_NAME="$ISO_STEM.iso"
ISO_PATH="$DIST_DIR/$ISO_NAME"
ISO_VOLUME="AEVORA_${PRODUCT_VERSION//./_}"
CHECKSUM_NAME="SHA256SUMS"
CHECKSUM_PATH="$DIST_DIR/$CHECKSUM_NAME"
SIGNATURE_PATH="$DIST_DIR/$CHECKSUM_NAME.asc"
BUILD_INFO_PATH="$DIST_DIR/$ISO_STEM.build-info.txt"
RELEASE_LOG_PATH="$DIST_DIR/$ISO_STEM.build.log"
RELEASE_SIGNING_KEY="${RELEASE_SIGNING_KEY:-}"
REPRODUCIBILITY_CHECK=0
# "minimal" (default): native Debian XFCE system with Aevora branding, the
# Aevora Welcome Center and App Center. "full": additionally integrates the
# original Aevora browser desktop and local services under /opt/aevora.
PROFILE="${AEVORA_PROFILE:-minimal}"
MIRROR="${AEVORA_MIRROR:-http://deb.debian.org/debian}"
SECURITY_MIRROR="${AEVORA_SECURITY_MIRROR:-http://security.debian.org/debian-security}"
REPOSITORY_URI="${AEVORA_REPOSITORY_URI:-}"
REPOSITORY_SUITE="${AEVORA_REPOSITORY_SUITE:-}"
REPOSITORY_KEYRING="${AEVORA_REPOSITORY_KEYRING:-}"
LOG_DIR=""
CURRENT_STAGE_LOG=""

clear_release_outputs() {
  rm -f -- \
    "$ISO_PATH" \
    "$CHECKSUM_PATH" \
    "$SIGNATURE_PATH" \
    "$BUILD_INFO_PATH" \
    "$RELEASE_LOG_PATH"
}

# Name the live-build stage that failed so repository, package, kernel and
# bootloader problems are reported as such instead of a bare line number.
diagnose_live_build_failure() {
  [[ -n "$CURRENT_STAGE_LOG" && -s "$CURRENT_STAGE_LOG" ]] || return 0
  local stage
  if grep -Eiq 'Read-only file system|Input/output error|Structure needs cleaning|No space left on device' "$CURRENT_STAGE_LOG"; then
    printf '[build-iso] STOP: the build log reports a storage or filesystem error. Do not remount read-write, run fsck on a mounted filesystem, or delete the retained build tree; inspect the runner storage first.\n' >&2
  fi
  stage="$(grep -Eo 'lb (bootstrap|chroot|binary|source|installer)[a-z_-]*' "$CURRENT_STAGE_LOG" | tail -n 1 || true)"
  printf '[build-iso] Full log: %s\n' "$CURRENT_STAGE_LOG" >&2
  [[ -n "$stage" ]] || return 0
  printf '[build-iso] Last live-build stage: %s\n' "${stage#lb }" >&2
  case "$stage" in
    *bootstrap*) printf '[build-iso] Hint: debootstrap failed - check the Debian mirror, network access and debian-archive-keyring.\n' >&2 ;;
    *package-lists*|*install-packages*|*packages*) printf '[build-iso] Hint: a package could not be installed - run scripts/preflight.sh to check package names against the Trixie index.\n' >&2 ;;
    *linux-image*) printf '[build-iso] Hint: the kernel stage failed - linux-image-amd64 must be installable.\n' >&2 ;;
    *grub*|*loopback*|*iso*) printf '[build-iso] Hint: the bootloader/ISO stage failed - grub-pc-bin, grub-efi-amd64-bin, mtools and xorriso are required.\n' >&2 ;;
  esac
}

source_revision() {
  if [[ -n "${AEVORA_SOURCE_REVISION:-}" ]]; then
    printf '%s\n' "$AEVORA_SOURCE_REVISION"
  elif command -v git >/dev/null 2>&1; then
    git rev-parse --verify HEAD 2>/dev/null || printf 'archive-source\n'
  else
    printf 'archive-source\n'
  fi
}

# Stream combined command output to the worker console and the saved log.
# Propagate tee failures as well as command failures so a full or damaged
# filesystem cannot silently produce an unlogged release.
run_logged() {
  local log="$1"
  shift
  CURRENT_STAGE_LOG="$log"
  local -a pipeline_status=()
  set +e
  "$@" 2>&1 | tee -a -- "$log" >&2
  pipeline_status=("${PIPESTATUS[@]}")
  set -e
  if ((pipeline_status[1] != 0)); then
    printf '[build-iso] STOP: failed to write build log %s; the filesystem may be full or unavailable.\n' "$log" >&2
  fi
  if ((pipeline_status[0] != 0)); then
    return "${pipeline_status[0]}"
  fi
  return "${pipeline_status[1]}"
}

report_error() {
  local status="$?"
  local line="$1"
  if [[ "$REPRODUCIBILITY_CHECK" -eq 0 ]]; then
    if clear_release_outputs; then
      printf "\n[build-iso] ERROR at line %s; release outputs were removed\n" "$line" >&2
    else
      printf "\n[build-iso] ERROR at line %s; output cleanup failed because storage may be unavailable\n" "$line" >&2
    fi
    diagnose_live_build_failure
  else
    printf "\n[build-iso] ERROR at line %s during reproducibility check\n" "$line" >&2
  fi
  exit "$status"
}

report_interruption() {
  local signal_name="$1"
  local status=1
  case "$signal_name" in
    INT) status=130 ;;
    TERM) status=143 ;;
  esac

  if [[ "$REPRODUCIBILITY_CHECK" -eq 0 ]]; then
    if clear_release_outputs; then
      printf "\n[build-iso] ERROR: build interrupted by SIG%s; release outputs were removed\n" \
        "$signal_name" >&2
    else
      printf "\n[build-iso] ERROR: build interrupted by SIG%s; release cleanup failed because storage may be unavailable\n" \
        "$signal_name" >&2
    fi
  else
    printf "\n[build-iso] ERROR: reproducibility check interrupted by SIG%s\n" \
      "$signal_name" >&2
  fi
  exit "$status"
}

trap 'report_error "$LINENO"' ERR
trap 'report_interruption INT' INT
trap 'report_interruption TERM' TERM

sign_release_checksum() {
  if [[ -z "$RELEASE_SIGNING_KEY" ]]; then
    printf '[build-iso] Release signing skipped: set RELEASE_SIGNING_KEY for a signed release.\n'
    return 0
  fi

  command -v gpg >/dev/null 2>&1 || {
    echo "[build-iso] ERROR: gpg is required when RELEASE_SIGNING_KEY is set." >&2
    return 1
  }

  printf '[build-iso] Signing checksum with release key %s...\n' "$RELEASE_SIGNING_KEY"
  gpg \
    --batch \
    --yes \
    --armor \
    --detach-sign \
    --local-user "$RELEASE_SIGNING_KEY" \
    --output "$SIGNATURE_PATH" \
    "$CHECKSUM_PATH"
  [[ -s "$SIGNATURE_PATH" ]] || {
    echo "[build-iso] ERROR: gpg did not create a non-empty release signature." >&2
    return 1
  }
}

run_preflight() {
  local source_root="$1"
  (
    cd -- "$source_root"
    printf '[build-iso] Running Python syntax check before local service smoke test...\n'
    if ! python3 -m compileall -q services tests; then
      echo "[build-iso] ERROR: Python syntax check failed; refusing to run the local service smoke test or live-build. Both commands skipped." >&2
      exit 1
    fi
    if ! python3 -m compileall -q native; then
      echo "[build-iso] ERROR: native application syntax check failed; refusing to run live-build." >&2
      exit 1
    fi
    printf '[build-iso] Python syntax check passed.\n'

    printf '[build-iso] Running local service smoke test before live-build...\n'
    if ! python3 -m unittest tests.test_local_services -v; then
      echo "[build-iso] ERROR: local service smoke test failed; refusing to run live-build." >&2
      exit 1
    fi
    printf '[build-iso] Local service smoke test passed.\n'
  )
}

run_static_preflight() {
  local source_root="$1"
  (
    cd -- "$source_root"
    fail() { echo "[build-iso] ERROR: $*" >&2; exit 1; }
    local required
    for required in \
      iso/config \
      iso/config/bootloaders/grub-pc/grub.cfg \
      iso/config/bootloaders/grub-efi/grub.cfg \
      iso/config/package-lists/aevora.list.chroot \
      iso/config/package-lists/installer.list.binary \
      iso/config/hooks/live/9400-aevora-branding.hook.chroot \
      iso/config/hooks/live/9500-aevora-setup.hook.chroot \
      iso/config/includes.chroot/etc/live/config.conf.d/10-aevora.conf \
      iso/config/includes.chroot/usr/share/calamares/branding/aevora/branding.desc \
      iso/config/includes.chroot/etc/systemd/system/aevora-network.service \
      iso/config/includes.chroot/etc/systemd/system/aevora-bluetooth.service \
      iso/config/includes.chroot/etc/systemd/user/aevora-audio.service \
      iso/config/includes.chroot/etc/apt/sources.list.d/aevora.sources \
      iso/config/includes.chroot/etc/polkit-1/rules.d/49-aevora-install.rules \
      iso/config/includes.chroot/usr/share/polkit-1/actions/org.aevora.install.policy \
      iso/config/includes.chroot/etc/xdg/autostart/aevora-installer-service.desktop \
      iso/config/includes.chroot/etc/polkit-1/rules.d/50-aevora-packages.rules \
      iso/config/includes.chroot/usr/local/libexec/aevora-calamares \
      iso/config/includes.chroot/usr/local/libexec/aevora-package-helper \
      native/aevora_native/welcome.py \
      native/aevora_native/appcenter.py \
      native/bin/aevora-welcome \
      native/bin/aevora-app-center \
      native/autostart/aevora-welcome.desktop \
      apps/packages/catalog.json \
      services/network/network_service.py \
      services/bluetooth/bluetooth_service.py \
      services/package-manager/installer.py \
      services/search-indexer/search_indexer.py \
      scripts/preflight.sh \
      scripts/verify-iso.sh \
      scripts/build-aevora-update-center.sh \
      scripts/setup-aevora-repo-key.sh \
      scripts/update-aevora-repo.sh \
      scripts/publish-aevora-update.sh \
      scripts/setup-aevora-repo-server.sh \
      scripts/extract-aevora-update.py \
      scripts/verify-aevora-repo.py \
      scripts/set-aevora-repo-uri.py \
      scripts/set-image-version.py \
      scripts/check-package-list-conflicts.py \
      scripts/build-all.sh \
      scripts/diagnose-build.sh \
      scripts/resolve-source-date-epoch.sh \
      iso/config/package-lists/installer-grub-bios.list.binary \
      iso/config/package-lists/installer-grub-uefi.list.binary \
      packaging/aevora-update-center/DEBIAN/control \
      packaging/aevora-update-center/usr/bin/aevora-update-center \
      packaging/aevora-update-center/usr/libexec/aevora-update-center/check-updates \
      packaging/aevora-update-center/usr/lib/systemd/system/aevora-update-center-check.service \
      packaging/aevora-update-center/usr/lib/systemd/system/aevora-update-center.timer \
      iso/config/includes.chroot/usr/share/keyrings/aevora-archive-keyring.gpg \
      scripts/build-amd64-on-pi.sh; do
      [[ -e "$required" ]] || fail "missing critical source: $required"
    done
    grep -q -- '--distribution trixie' scripts/build-iso.sh ||
      fail "live-build distribution is not pinned to Trixie."
    python3 scripts/check-package-list-conflicts.py ||
      fail "live-build package lists contain a mutually exclusive GRUB install request."
    cmp -s iso/config/bootloaders/grub-pc/grub.cfg iso/config/bootloaders/grub-efi/grub.cfg ||
      fail "BIOS and UEFI GRUB menus differ; keep grub-pc/grub.cfg and grub-efi/grub.cfg identical."

    local list=iso/config/package-lists/aevora.list.chroot
    local package
    for package in linux-image-amd64 live-boot live-config grub-pc-bin grub-efi-amd64-bin \
      network-manager bluez pipewire calamares calamares-settings-debian xfce4 lightdm; do
      grep -qx -- "$package" "$list" || fail "$package is absent from the image package list."
    done
    # Package names that no longer exist in Debian Trixie.
    for package in policykit-1 dnsutils; do
      ! grep -qx -- "$package" "$list" || fail "$package does not exist in Debian Trixie; remove it from $list."
    done
    grep -qx -- grub-pc iso/config/package-lists/installer-grub-bios.list.binary ||
      fail "grub-pc is required in the BIOS-only offline Calamares package list."
    for package in grub-efi grub-efi-amd64 grub-efi-amd64-signed; do
      grep -qx -- "$package" iso/config/package-lists/installer-grub-uefi.list.binary ||
        fail "$package is required in the UEFI-only offline Calamares package list."
    done

    ! grep -Rs --exclude-dir=node_modules 'Access-Control-Allow-Origin: \*' services apps >/dev/null ||
      fail "wildcard CORS remains in source."
    ! grep -Rs --exclude-dir=node_modules 'shell=True' services scripts native --exclude='build-iso.sh' >/dev/null ||
      fail "shell=True remains in native boundaries."
    ! grep -Rs --exclude-dir=node_modules 'trusted=yes' iso/config services scripts native --exclude='build-iso.sh' >/dev/null ||
      fail "trusted=yes would bypass APT signature verification."
    grep -Fq 'URIs: https://aevora-release-hub.replit.app/api/apt/stable/' \
      iso/config/includes.chroot/etc/apt/sources.list.d/aevora.sources ||
      fail "Aevora source must use the configured Release Hub stable channel."
    grep -Fq 'Suites: trixie' iso/config/includes.chroot/etc/apt/sources.list.d/aevora.sources ||
      fail "Aevora repository suite must match Debian Trixie."
    grep -Fq 'Signed-By: /usr/share/keyrings/aevora-archive-keyring.gpg' \
      iso/config/includes.chroot/etc/apt/sources.list.d/aevora.sources ||
      fail "Aevora repository must use its dedicated public keyring."
    [[ ! -e iso/config/includes.chroot/etc/calamares/settings.conf ]] ||
      fail "Aevora must not replace Debian's known-good Calamares module chain."
    # Package-owned launchers must never be replaced by simplified copies.
    local launcher
    for launcher in firefox-esr thunar xfce4-terminal calamares-install-debian; do
      [[ ! -e "iso/config/includes.chroot/usr/share/applications/$launcher.desktop" ]] ||
        fail "includes.chroot must not override the packaged $launcher.desktop launcher."
    done

    local artwork
    for artwork in aevora-boot-art.png aevora-home-wallpaper.png aevora-lock-wallpaper.png \
      aevora-logo.png aevora-installer-welcome.png; do
      [[ -s "branding/$artwork" ]] || fail "missing artwork branding/$artwork."
    done
    # Tracked image copies must match the canonical branding assets.
    local pair
    for pair in \
      "aevora-home-wallpaper.png:usr/share/backgrounds/aevora/aevora-home-wallpaper.png" \
      "aevora-lock-wallpaper.png:usr/share/backgrounds/aevora/aevora-lock-wallpaper.png" \
      "aevora-boot-art.png:usr/share/backgrounds/aevora/aevora-boot-art.png" \
      "aevora-boot-art.png:usr/share/plymouth/themes/aevora/aevora-boot-art.png" \
      "aevora-logo.png:usr/share/pixmaps/aevora.png" \
      "aevora-logo.png:usr/share/calamares/branding/aevora/aevora-logo.png" \
      "aevora-installer-welcome.png:usr/share/calamares/branding/aevora/aevora-installer-welcome.png"; do
      cmp -s "branding/${pair%%:*}" "iso/config/includes.chroot/${pair#*:}" ||
        fail "iso/config/includes.chroot/${pair#*:} differs from branding/${pair%%:*}."
    done
    local image
    while IFS= read -r image; do
      [[ -s "iso/config/includes.chroot/usr/share/calamares/branding/aevora/$image" ]] ||
        fail "Calamares branding image $image is missing."
    done < <(sed -n 's/^ *\(productLogo\|productIcon\|productWelcome\): *"\(.*\)"/\2/p' \
      iso/config/includes.chroot/usr/share/calamares/branding/aevora/branding.desc)
  )
}

run_reproducibility_check() {
  [[ "$#" -eq 0 ]] || {
    echo "[build-iso] ERROR: --reproducibility-check does not accept positional arguments." >&2
    return 2
  }

  local epoch
  epoch="$("$ROOT/scripts/resolve-source-date-epoch.sh")" || return 1

  local revision
  revision="$(source_revision)"

  local workspace
  workspace="$(mktemp -d "${TMPDIR:-/tmp}/aevora-reproducibility.XXXXXX")"
  local first="$workspace/build-1"
  local second="$workspace/build-2"
  local first_log="$workspace/build-1.log"
  local second_log="$workspace/build-2.log"
  mkdir -p "$first" "$second"

  # Use the current source snapshot rather than a Git worktree so the check
  # also proves uncommitted changes exactly as they will be built. The HEAD
  # revision and epoch are still recorded as the reproducibility inputs.
  for destination in "$first" "$second"; do
    tar \
      --exclude='./.git' \
      --exclude='./.local' \
      --exclude='./.agents' \
      --exclude='./node_modules' \
      --exclude='./iso/build' \
      --exclude='./iso/dist' \
      --exclude='./iso/logs' \
      --exclude='./backups' \
      --exclude='./dist' \
      --exclude='./attached_assets' \
      --exclude='*/__pycache__' \
      --exclude='*.pyc' \
      --exclude='*.tsbuildinfo' \
      -C "$ROOT" \
      -cf - . |
      tar -C "$destination" -xf -
  done

  printf '[build-iso] Reproducibility check started.\n'
  printf '[build-iso] Source revision: %s\n' "$revision"
  printf '[build-iso] SOURCE_DATE_EPOCH: %s\n' "$epoch"
  printf '[build-iso] Build 1 source: %s\n' "$first"
  printf '[build-iso] Build 2 source: %s\n' "$second"

  if ! (
    cd "$first"
    SOURCE_DATE_EPOCH="$epoch" ./scripts/build-iso.sh
  ) >"$first_log" 2>&1; then
    printf '[build-iso] ERROR: reproducibility build 1 failed.\n' >&2
    printf '[build-iso] Build 1 log: %s\n' "$first_log" >&2
    tail -n 40 "$first_log" >&2
    printf '[build-iso] Reproducibility workspace retained: %s\n' "$workspace" >&2
    return 1
  fi

  if ! (
    cd "$second"
    SOURCE_DATE_EPOCH="$epoch" ./scripts/build-iso.sh
  ) >"$second_log" 2>&1; then
    printf '[build-iso] ERROR: reproducibility build 2 failed.\n' >&2
    printf '[build-iso] Build 2 log: %s\n' "$second_log" >&2
    tail -n 40 "$second_log" >&2
    printf '[build-iso] Reproducibility workspace retained: %s\n' "$workspace" >&2
    return 1
  fi

  local first_iso="$first/iso/dist/$ISO_NAME"
  local second_iso="$second/iso/dist/$ISO_NAME"
  local first_hash
  local second_hash
  first_hash="$(sha256sum "$first_iso" | cut -d ' ' -f 1)"
  second_hash="$(sha256sum "$second_iso" | cut -d ' ' -f 1)"

  printf '[build-iso] Build 1 SHA256: %s\n' "$first_hash"
  printf '[build-iso] Build 2 SHA256: %s\n' "$second_hash"

  if [[ "$first_hash" != "$second_hash" ]]; then
    local first_size
    local second_size
    local first_difference
    first_size="$(wc -c < "$first_iso" | tr -d '[:space:]')"
    second_size="$(wc -c < "$second_iso" | tr -d '[:space:]')"
    first_difference="$(
      {
        cmp -l "$first_iso" "$second_iso" || true
      } | head -n 1
    )"
    printf '[build-iso] ERROR: reproducibility check FAILED; ISO SHA-256 values differ.\n' >&2
    printf '[build-iso] Build 1 size: %s bytes\n' "$first_size" >&2
    printf '[build-iso] Build 2 size: %s bytes\n' "$second_size" >&2
    printf '[build-iso] First differing byte (cmp -l): %s\n' "${first_difference:-unavailable}" >&2
    printf '[build-iso] Build 1 log: %s\n' "$first_log" >&2
    printf '[build-iso] Build 2 log: %s\n' "$second_log" >&2
    printf '[build-iso] Reproducibility workspace retained: %s\n' "$workspace" >&2
    return 1
  fi

  printf '[build-iso] Reproducibility check passed: both clean builds produced the same ISO.\n'
  rm -rf -- "$workspace"
}

# This mode exercises the real preflight against an isolated source tree. It
# intentionally stops before dependency, root, staging, and live-build checks
# so regression tests can remain unprivileged and artifact-free.
if [[ "${1:-}" == "--preflight-only" ]]; then
  [[ "$#" -eq 2 ]] || {
    echo "[build-iso] ERROR: --preflight-only requires a source tree path." >&2
    exit 2
  }
  PREFLIGHT_ROOT="$(cd -- "$2" 2>/dev/null && pwd)" || {
    echo "[build-iso] ERROR: preflight source tree does not exist: $2" >&2
    exit 2
  }
  [[ -d "$PREFLIGHT_ROOT/services" && -d "$PREFLIGHT_ROOT/tests" ]] || {
    echo "[build-iso] ERROR: preflight source tree must contain services/ and tests/." >&2
    exit 2
  }
  run_preflight "$PREFLIGHT_ROOT"
  run_static_preflight "$PREFLIGHT_ROOT"
  printf '[build-iso] Preflight-only mode passed; live-build skipped.\n'
  exit 0
fi

if [[ "${1:-}" == "--reproducibility-check" ]]; then
  REPRODUCIBILITY_CHECK=1
  if ! run_reproducibility_check "${@:2}"; then
    exit 1
  fi
  exit 0
fi

case "$PROFILE" in
  minimal|full) ;;
  *)
    echo "[build-iso] ERROR: AEVORA_PROFILE must be 'minimal' or 'full' (got '$PROFILE')." >&2
    exit 2
    ;;
esac
[[ "$#" -eq 0 ]] || {
  echo "[build-iso] ERROR: unexpected argument: $1 (use AEVORA_PROFILE=minimal|full)." >&2
  exit 2
}

# Serialize all builds and cleanup before touching release files or iso/build.
# A locked build leaves prior artifacts untouched when another process starts.
command -v flock >/dev/null 2>&1 || {
  echo "[build-iso] ERROR: flock from util-linux is required to prevent concurrent builds." >&2
  exit 1
}
if ! mkdir -p "$ROOT/iso" || ! ( : > "$ROOT/iso/.aevora-build.lock" ); then
  echo "[build-iso] ERROR: cannot create the build lock; check filesystem state and permissions." >&2
  exit 1
fi
exec 9>"$ROOT/iso/.aevora-build.lock"
if ! flock -n 9; then
  echo "[build-iso] ERROR: another Aevora build or cleanup is active; no release files were changed." >&2
  exit 1
fi

# Remove any previous release before dependency checks or the Python preflight.
# This prevents an early refusal from leaving files that look like a current
# release. The ERR trap repeats this cleanup for failures after the build starts.
clear_release_outputs

for command_name in python3 lb xorriso debootstrap sha256sum tar curl dpkg xz; do
  command -v "$command_name" >/dev/null 2>&1 || {
    echo "[build-iso] ERROR: $command_name is required. Run scripts/install-dependencies.sh on a Debian 13 amd64 build machine." >&2
    exit 1
  }
done
if [[ "$(id -u)" -ne 0 ]]; then
  echo "[build-iso] ERROR: Debian live-build must run as root or through a reviewed sudo invocation." >&2
  exit 1
fi

SOURCE_DATE_EPOCH="$("$ROOT/scripts/resolve-source-date-epoch.sh")" || exit 1
export SOURCE_DATE_EPOCH

run_preflight "$ROOT"
run_static_preflight "$ROOT"
# Host operating system, architecture, build tools, free disk space, Debian
# repository reachability and package availability.
"$ROOT/scripts/preflight.sh" --host

BUILD_DIR="$ROOT/iso/build"
CONFIG_SOURCE="$ROOT/iso/config"
LOG_DIR="$ROOT/iso/logs/build-$(date -u +%Y%m%dT%H%M%SZ)-$$"
mkdir -p "$LOG_DIR"
printf '[build-iso] Profile: %s\n' "$PROFILE"
printf '[build-iso] Build logs: %s\n' "$LOG_DIR"

[[ -d "$CONFIG_SOURCE" ]] || {
  echo "[build-iso] ERROR: live-build configuration is missing at iso/config/." >&2
  exit 1
}

# Never delete a previous build tree while live-build still has filesystems
# mounted inside it (an interrupted build can leave proc/sys/devpts mounts).
if [[ -r /proc/mounts ]] && awk -v dir="$BUILD_DIR" '$2 == dir || index($2, dir "/") == 1 { found = 1 } END { exit !found }' /proc/mounts; then
  echo "[build-iso] ERROR: filesystems are still mounted below $BUILD_DIR; run scripts/clean-build.sh first." >&2
  exit 1
fi

# Build from a clean directory so stale package indexes or previous artifacts
# cannot change the result. Release outputs are cleared by the ERR trap if any
# later step fails, while iso/build is intentionally left in place for
# live-build diagnostics. The source configuration remains under version
# control in iso/config/.
rm -rf -- "$BUILD_DIR"
mkdir -p "$BUILD_DIR" "$DIST_DIR"
cp -a "$CONFIG_SOURCE" "$BUILD_DIR/config"
STAGED_CHROOT="$BUILD_DIR/config/includes.chroot"
install -d -m 0755 "$STAGED_CHROOT/usr/share/aevora"
install -m 0644 "$ROOT/version.json" "$STAGED_CHROOT/usr/share/aevora/version.json"
python3 "$ROOT/scripts/set-image-version.py" \
  "$BUILD_DIR/config" "$SOURCE_VERSION" "$PRODUCT_VERSION" \
  "$STAGED_CHROOT/usr/share/aevora/version.json"
if [[ "$PROFILE" == full ]]; then
  source_file="$STAGED_CHROOT/etc/apt/sources.list.d/aevora.sources"
  existing_uri="$(sed -n 's/^URIs:[[:space:]]*//p' "$source_file")"
  existing_suite="$(sed -n 's/^Suites:[[:space:]]*//p' "$source_file")"
  existing_keyring="$(sed -n 's/^Signed-By:[[:space:]]*//p' "$source_file")"
  if [[ -n "$REPOSITORY_URI" || -n "$REPOSITORY_SUITE" || -n "$REPOSITORY_KEYRING" ]]; then
    python3 "$ROOT/scripts/set-aevora-repo-uri.py" \
      "$source_file" \
      "${REPOSITORY_URI:-$existing_uri}" \
      "${REPOSITORY_SUITE:-$existing_suite}" \
      "${REPOSITORY_KEYRING:-$existing_keyring}"
    printf '[build-iso] Aevora APT source configured for this image.\n'
  fi
  REPOSITORY_URI="$(sed -n 's/^URIs:[[:space:]]*//p' "$source_file")"
  REPOSITORY_SUITE="$(sed -n 's/^Suites:[[:space:]]*//p' "$source_file")"
  REPOSITORY_KEYRING="$(sed -n 's/^Signed-By:[[:space:]]*//p' "$source_file")"
fi

# GRUB menu artwork for both BIOS (grub-pc) and UEFI (grub-efi). The font
# enables the graphical menu; without it GRUB falls back to its text menu.
for bootloader in grub-pc grub-efi; do
  install -m 0644 "$ROOT/branding/aevora-boot-art.png" \
    "$BUILD_DIR/config/bootloaders/$bootloader/aevora-boot-art.png"
  if [[ -s /usr/share/grub/unicode.pf2 ]]; then
    install -m 0644 /usr/share/grub/unicode.pf2 "$BUILD_DIR/config/bootloaders/$bootloader/unicode.pf2"
  fi
done
[[ -s /usr/share/grub/unicode.pf2 ]] ||
  printf '[build-iso] NOTE: /usr/share/grub/unicode.pf2 not found; the boot menu will use GRUB text mode.\n'

install -d -m 0755 "$STAGED_CHROOT/etc/aevora"
printf '%s\n' "$PROFILE" > "$STAGED_CHROOT/etc/aevora/build-profile"

# Native Aevora applications (every profile). Tar filters generated
# development artifacts and normalizes staged mtimes for reproducible input.
NATIVE_ROOT="$STAGED_CHROOT/usr/lib/aevora/native"
mkdir -p "$NATIVE_ROOT" "$STAGED_CHROOT/usr/bin" "$STAGED_CHROOT/usr/share/aevora" \
  "$STAGED_CHROOT/usr/share/applications" "$STAGED_CHROOT/etc/xdg/autostart"
tar \
  --sort=name \
  --mtime="@${SOURCE_DATE_EPOCH}" \
  --owner=0 \
  --group=0 \
  --numeric-owner \
  --exclude='*/__pycache__' \
  --exclude='*.pyc' \
  -C "$ROOT/native" \
  -cf - \
  aevora_native |
  tar -C "$NATIVE_ROOT" -xf -
install -m 0755 "$ROOT/native/bin/aevora-welcome" "$ROOT/native/bin/aevora-app-center" "$STAGED_CHROOT/usr/bin/"
install -m 0644 "$ROOT"/native/applications/*.desktop "$STAGED_CHROOT/usr/share/applications/"
install -m 0644 "$ROOT/native/autostart/aevora-welcome.desktop" "$STAGED_CHROOT/etc/xdg/autostart/"
install -m 0644 "$ROOT/apps/packages/catalog.json" "$STAGED_CHROOT/usr/share/aevora/catalog.json"

if [[ "$PROFILE" == minimal ]]; then
  # The minimal image is a native XFCE system: remove the browser desktop,
  # local service units and their privileged helpers from the staged copy
  # only. iso/config/ itself is never modified.
  for full_only in \
    etc/systemd/system/aevora-bluetooth.service \
    etc/systemd/system/aevora-config.service \
    etc/systemd/system/aevora-file-manager.service \
    etc/systemd/system/aevora-network.service \
    etc/systemd/system/aevora-package-manager.service \
    etc/systemd/system/aevora-prototype.service \
    etc/systemd/system/aevora-search-indexer.service \
    etc/systemd/system/aevora-server-gateway.service \
    etc/systemd/system/aevora-telemetry.service \
    etc/systemd/user/aevora-audio.service \
    etc/xdg/autostart/aevora-browser.desktop \
    etc/xdg/autostart/aevora-boot-audio.desktop \
    etc/xdg/autostart/aevora-installer-service.desktop \
    etc/polkit-1/rules.d/49-aevora-install.rules \
    etc/polkit-1/rules.d/50-aevora-packages.rules \
    usr/share/polkit-1/actions/org.aevora.install.policy \
    usr/local/libexec/aevora-calamares \
    usr/local/libexec/aevora-package-helper \
    usr/share/applications/aevora-prototype.desktop \
    usr/share/applications/aevora-settings.desktop \
    usr/share/applications/aevora-hardware-test.desktop \
    usr/share/applications/aevora-installer.desktop \
    etc/apt/sources.list.d/aevora.sources \
    etc/default/aevora; do
    rm -f -- "${STAGED_CHROOT:?}/$full_only"
  done
else
  # The full profile stages the original application and service prototypes
  # under /opt/aevora, as before.
  IMAGE_ROOT="$STAGED_CHROOT/opt/aevora"
  mkdir -p "$IMAGE_ROOT"
  tar \
    --sort=name \
    --mtime="@${SOURCE_DATE_EPOCH}" \
    --owner=0 \
    --group=0 \
    --numeric-owner \
    --exclude='*/.git' \
    --exclude='*/.local' \
    --exclude='*/.agents' \
    --exclude='*/node_modules' \
    --exclude='*/__pycache__' \
    --exclude='*.pyc' \
    --exclude='*.tsbuildinfo' \
    --exclude='*/.installed-packages' \
    -C "$ROOT" \
    -cf - \
     apps services server database docs scripts packaging branding tests README.md version.json |
    tar -C "$IMAGE_ROOT" -xf -
  install -m 0644 "$STAGED_CHROOT/usr/share/aevora/version.json" "$IMAGE_ROOT/version.json"
  for artwork_name in aevora-boot-art.png aevora-boot-menu.ogg aevora-home-wallpaper.png aevora-lock-wallpaper.png; do
    [[ -s "$IMAGE_ROOT/branding/$artwork_name" ]] || {
      echo "[build-iso] ERROR: branding asset was not staged into the image root: $artwork_name" >&2
      exit 1
    }
  done
  # An APT source without its signing key makes every "apt-get update" fail,
  # which would break system updates. Ship the source only with its key.
  if [[ ! -s "$STAGED_CHROOT/usr/share/keyrings/aevora-archive-keyring.gpg" ]]; then
    rm -f -- "$STAGED_CHROOT/etc/apt/sources.list.d/aevora.sources"
    printf '[build-iso] NOTE: Aevora public keyring is not bundled; the Aevora APT source was left out. Debian packages remain available.\n'
  fi
fi

for staged in \
  usr/share/backgrounds/aevora/aevora-home-wallpaper.png \
  usr/share/backgrounds/aevora/aevora-lock-wallpaper.png \
  usr/share/plymouth/themes/aevora/aevora-boot-art.png \
  usr/lib/aevora/native/aevora_native/welcome.py \
  usr/bin/aevora-welcome \
  etc/aevora/build-profile; do
  [[ -s "$STAGED_CHROOT/$staged" ]] || {
    echo "[build-iso] ERROR: required image file was not staged: /$staged" >&2
    exit 1
  }
done

cd "$BUILD_DIR"
run_logged "$LOG_DIR/lb-config.log" lb config \
  --mode debian \
  --distribution trixie \
  --architectures amd64 \
  --linux-flavours amd64 \
  --binary-images iso-hybrid \
  --bootloaders grub-pc,grub-efi \
  --archive-areas "main contrib non-free-firmware" \
  --mirror-bootstrap "$MIRROR" \
  --mirror-chroot "$MIRROR" \
  --mirror-binary "$MIRROR" \
  --mirror-chroot-security "$SECURITY_MIRROR" \
  --mirror-binary-security "$SECURITY_MIRROR" \
  --security true \
  --updates true \
  --apt-secure true \
  --debian-installer live \
  --apt-recommends true \
  --iso-application "Aevora OS ${PRODUCT_VERSION}" \
  --iso-publisher "Aevora OS Project" \
  --iso-preparer "Aevora live-build" \
  --iso-volume "$ISO_VOLUME" \
  --bootappend-live "boot=live components quiet splash"
run_logged "$LOG_DIR/lb-build.log" lb build

mapfile -t images < <(find "$BUILD_DIR" -maxdepth 1 -type f -name '*.iso' -print)
if [[ "${#images[@]}" -ne 1 ]]; then
  echo "[build-iso] ERROR: expected exactly one ISO in $BUILD_DIR, found ${#images[@]}; live-build did not finish the binary stage." >&2
  CURRENT_STAGE_LOG="$LOG_DIR/lb-build.log"
  diagnose_live_build_failure
  exit 1
fi
CURRENT_STAGE_LOG=""
install -m 0644 "${images[0]}" "$ISO_PATH"
"$ROOT/scripts/verify-iso.sh" --structure "$ISO_PATH"
(
  cd "$DIST_DIR"
  sha256sum "$ISO_NAME" > "$CHECKSUM_NAME"
)
sign_release_checksum
install -m 0644 "$LOG_DIR/lb-build.log" "$RELEASE_LOG_PATH"

{
  printf 'Aevora OS image: %s\n' "$ISO_NAME"
  printf 'Version: %s\n' "$PRODUCT_VERSION"
  printf 'Profile: %s\n' "$PROFILE"
  printf 'Architecture: amd64\n'
  printf 'Distribution: Debian 13 (Trixie)\n'
  printf 'Bootloaders: GRUB (Legacy BIOS and UEFI)\n'
  printf 'SOURCE_DATE_EPOCH: %s\n' "$SOURCE_DATE_EPOCH"
  printf 'Source revision: %s\n' "$(source_revision)"
  printf 'live-build: %s\n' "$(lb --version 2>/dev/null | head -n 1 || printf 'unavailable')"
  printf 'Debian mirror: %s\n' "$MIRROR"
  printf 'Security mirror: %s\n' "$SECURITY_MIRROR"
  if [[ "$PROFILE" == full && -s "$STAGED_CHROOT$REPOSITORY_KEYRING" ]]; then
    printf 'Aevora repository URI: %s\n' "$REPOSITORY_URI"
    printf 'Aevora repository suite: %s\n' "$REPOSITORY_SUITE"
    printf 'Aevora keyring: %s\n' "$REPOSITORY_KEYRING"
    printf 'Build command: sudo env AEVORA_PROFILE=full'
    [[ -z "${AEVORA_REPOSITORY_URI:-}" ]] || printf ' AEVORA_REPOSITORY_URI=%q' "$AEVORA_REPOSITORY_URI"
    [[ -z "${AEVORA_REPOSITORY_SUITE:-}" ]] || printf ' AEVORA_REPOSITORY_SUITE=%q' "$AEVORA_REPOSITORY_SUITE"
    [[ -z "${AEVORA_REPOSITORY_KEYRING:-}" ]] || printf ' AEVORA_REPOSITORY_KEYRING=%q' "$AEVORA_REPOSITORY_KEYRING"
    printf ' SOURCE_DATE_EPOCH=%q scripts/build-iso.sh\n' "$SOURCE_DATE_EPOCH"
  elif [[ "$PROFILE" == full ]]; then
    printf 'Aevora repository: not included (selected public keyring missing)\n'
    printf 'Build command: sudo env AEVORA_PROFILE=full SOURCE_DATE_EPOCH=%s scripts/build-iso.sh\n' "$SOURCE_DATE_EPOCH"
  else
    printf 'Build command: sudo env AEVORA_PROFILE=%s SOURCE_DATE_EPOCH=%s scripts/build-iso.sh\n' "$PROFILE" "$SOURCE_DATE_EPOCH"
  fi
  printf 'Build log: %s\n' "$(basename "$RELEASE_LOG_PATH")"
  printf 'Verification: (cd iso/dist && sha256sum -c %s)\n' "$CHECKSUM_NAME"
  if [[ -s "$SIGNATURE_PATH" ]]; then
    printf 'Release signature: %s\n' "$(basename "$SIGNATURE_PATH")"
    printf 'Signature verification: gpg --verify iso/dist/%s iso/dist/%s\n' \
      "$(basename "$SIGNATURE_PATH")" "$CHECKSUM_NAME"
  else
    printf 'Release signature: not generated (set RELEASE_SIGNING_KEY for a signed release)\n'
  fi
  printf 'Boot testing: not recorded by the build; run scripts/test-iso.sh and keep its logs.\n'
} > "$BUILD_INFO_PATH"

printf '[build-iso] ISO output: %s\n' "$ISO_PATH"
printf '[build-iso] SHA256: %s\n' "$CHECKSUM_PATH"
if [[ -s "$SIGNATURE_PATH" ]]; then
  printf '[build-iso] Release signature: %s\n' "$SIGNATURE_PATH"
fi
printf '[build-iso] Build notes: %s\n' "$BUILD_INFO_PATH"
printf '[build-iso] Build log: %s\n' "$RELEASE_LOG_PATH"
printf '[build-iso] Next: scripts/verify-iso.sh %s && scripts/test-iso.sh all\n' "$ISO_PATH"
