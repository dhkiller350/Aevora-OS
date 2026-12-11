#!/usr/bin/env bash
# Build a signed APT repository from a ZIP of trusted .deb packages and publish
# it to the Pi over SSH. The Pi serves read-only repository files; it never
# receives the repository signing private key.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ZIP_FILE=""
VERSION=""
SSH_TARGET="${AEVORA_PI_SSH_TARGET:-}"
REMOTE_REPO_ROOT="${AEVORA_PI_REPOSITORY_ROOT:-/srv/aevora/www/repo}"
PUBLIC_KEYRING="${AEVORA_PUBLIC_KEYRING:-$ROOT/iso/config/includes.chroot/usr/share/keyrings/aevora-pi-archive-keyring.gpg}"
GNUPG_HOME="${AEVORA_GNUPG_HOME:-/srv/aevora/gnupg}"
CONFIRM=1

usage() {
  cat <<'EOF'
Publish trusted Aevora .deb updates to the Raspberry Pi APT repository.

Usage:
  scripts/publish-aevora-update.sh --zip UPDATE.zip --version 9.0.0.1 --target aevora@PI_HOST

Options:
  --zip FILE       ZIP containing one or more .deb packages only
  --version VALUE Human-readable release label, for example 9.0.0.1
  --target SSH     SSH destination (or set AEVORA_PI_SSH_TARGET)
  --yes            Skip the final interactive confirmation

Environment:
  AEVORA_PI_REPOSITORY_ROOT  Web-served /repo path on the Pi
  AEVORA_GNUPG_HOME          Private signing-key home on this trusted publisher
  AEVORA_PUBLIC_KEYRING      Public keyring used to verify the generated repo

APT package versions come from each .deb's control metadata, not --version.
EOF
}

fail() {
  printf '[publish-aevora-update] ERROR: %s\n' "$*" >&2
  exit 1
}

while (($#)); do
  case "$1" in
    --zip)
      (($# >= 2)) || fail "--zip needs a file path."
      ZIP_FILE="$2"
      shift 2
      ;;
    --version)
      (($# >= 2)) || fail "--version needs a value."
      VERSION="$2"
      shift 2
      ;;
    --target)
      (($# >= 2)) || fail "--target needs an SSH destination."
      SSH_TARGET="$2"
      shift 2
      ;;
    --yes)
      CONFIRM=0
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      fail "unknown option: $1 (use --help)."
      ;;
  esac
done

[[ -n "$ZIP_FILE" && -f "$ZIP_FILE" ]] || fail "provide an existing ZIP with --zip."
[[ "$VERSION" =~ ^[0-9]+(\.[0-9]+){1,3}([+~-][A-Za-z0-9.+_-]+)?$ && ${#VERSION} -le 48 ]] ||
  fail "release label must look like 9.0.0.1."
[[ "$SSH_TARGET" =~ ^[A-Za-z0-9._@:-]+$ && "$SSH_TARGET" != -* ]] ||
  fail "provide a safe SSH destination such as aevora@192.168.1.50."
[[ "$REMOTE_REPO_ROOT" =~ ^/[A-Za-z0-9._/-]+$ ]] ||
  fail "repository root must be an absolute path containing only letters, digits, dots, underscores, slashes and hyphens."
[[ "$REMOTE_REPO_ROOT" != *"/../"* && "$REMOTE_REPO_ROOT" != */.. && "$REMOTE_REPO_ROOT" != "/" ]] ||
  fail "unsafe Pi repository root."
[[ "$REMOTE_REPO_ROOT" != */ ]] || fail "repository root must not end with a slash."
[[ -s "$PUBLIC_KEYRING" ]] || fail "Aevora public keyring not found: $PUBLIC_KEYRING"
[[ -d "$GNUPG_HOME" ]] || fail "signing key home not found: $GNUPG_HOME"

for command in python3 dpkg dpkg-deb gpg gpgv rsync ssh sha256sum; do
  command -v "$command" >/dev/null 2>&1 || fail "required command is unavailable: $command"
done

tmp="$(mktemp -d "${TMPDIR:-/tmp}/aevora-update.XXXXXX")"
trap 'rm -rf -- "$tmp"' EXIT
mkdir -m 0700 "$tmp/packages" "$tmp/new-packages" "$tmp/previous-repository"

python3 "$ROOT/scripts/extract-aevora-update.py" "$ZIP_FILE" "$tmp/new-packages"
update_count=0
declare -A zipped_packages=()
printf '\n[publish-aevora-update] Packages to publish:\n'
while IFS= read -r -d '' package_file; do
  package_name="$(dpkg-deb --field "$package_file" Package)"
  package_version="$(dpkg-deb --field "$package_file" Version)"
  package_arch="$(dpkg-deb --field "$package_file" Architecture)"
  [[ "$package_name" =~ ^[a-z0-9][a-z0-9+.-]{0,127}$ ]] ||
    fail "invalid Debian package name in $(basename "$package_file")."
  [[ "$package_version" =~ ^[0-9][A-Za-z0-9.+:~_-]*$ ]] ||
    fail "invalid Debian package version in $(basename "$package_file")."
  [[ "$package_arch" == amd64 || "$package_arch" == all ]] ||
    fail "unsupported architecture '$package_arch' in $(basename "$package_file"); this repository publishes amd64 and architecture-independent packages."
  package_key="$package_name"
  [[ -z "${zipped_packages[$package_key]:-}" ]] ||
    fail "ZIP contains more than one version or architecture of $package_name. Include one release package."
  zipped_packages["$package_key"]=1
  printf '  %-32s %-20s %s\n' "$package_name" "$package_version" "$package_arch"
  update_count=$((update_count + 1))
done < <(find "$tmp/new-packages" -maxdepth 1 -type f -name '*.deb' -print0 | sort -z)
((update_count > 0)) || fail "ZIP contains no usable .deb packages."

printf '\nRelease label: %s\nPi SSH target:  %s\nWeb path:       %s\n' \
  "$VERSION" "$SSH_TARGET" "$REMOTE_REPO_ROOT"
printf 'ZIP SHA-256:    %s\n' "$(sha256sum "$ZIP_FILE" | cut -d ' ' -f 1)"
if ((CONFIRM)); then
  [[ -t 0 ]] || fail "interactive confirmation required; rerun with --yes to confirm non-interactively."
  read -r -p "Sign and publish these packages? [y/N] " answer
  [[ "$answer" == y || "$answer" == Y || "$answer" == yes || "$answer" == YES ]] ||
    fail "publication cancelled."
fi

ssh_options=(-o BatchMode=yes -o StrictHostKeyChecking=yes)
if ssh "${ssh_options[@]}" "$SSH_TARGET" bash -s -- "$REMOTE_REPO_ROOT" <<'REMOTE_CURRENT_REPO'; then
set -Eeuo pipefail
repo_root="$1"
if [[ -L "$repo_root" ]]; then
  [[ -s "$repo_root/dists/stable/InRelease" && -d "$repo_root/pool/main" ]] || exit 5
  exit 0
fi
if [[ -e "$repo_root" ]]; then
  exit 5
fi
exit 4
REMOTE_CURRENT_REPO
  rsync -a -e "ssh -o BatchMode=yes -o StrictHostKeyChecking=yes" -- \
    "$SSH_TARGET:$REMOTE_REPO_ROOT/" "$tmp/previous-repository/"
  gpgv --keyring "$PUBLIC_KEYRING" --output "$tmp/verified-previous-Release" \
    "$tmp/previous-repository/dists/stable/InRelease" ||
    fail "the currently published Pi repository does not verify; refusing to build on it."
  python3 "$ROOT/scripts/verify-aevora-repo.py" \
    "$tmp/previous-repository" "$tmp/verified-previous-Release" ||
    fail "the current Pi package pool does not match its signed metadata."
  while IFS= read -r -d '' old_package; do
    old_name="$(basename "$old_package")"
    [[ "$old_name" =~ ^[A-Za-z0-9][A-Za-z0-9+_.:~-]*\.deb$ ]] ||
      fail "unsafe package filename in the currently published repository: $old_name"
    [[ ! -e "$tmp/packages/$old_name" ]] ||
      fail "duplicate package filename in the currently published repository: $old_name"
    mv -- "$old_package" "$tmp/packages/$old_name"
  done < <(find "$tmp/previous-repository/pool/main" -type f -name '*.deb' -print0 | sort -z)
  printf '[publish-aevora-update] Previous signed package pool downloaded for retention.\n'
else
  status="$?"
  [[ "$status" -eq 4 ]] ||
    fail "could not inspect the current Pi repository; check SSH access and server setup."
  printf '[publish-aevora-update] No active repository found; preparing the first release.\n'
fi

new_count=0
while IFS= read -r -d '' package_file; do
  package_name="$(dpkg-deb --field "$package_file" Package)"
  package_version="$(dpkg-deb --field "$package_file" Version)"
  package_arch="$(dpkg-deb --field "$package_file" Architecture)"
  highest_version=""
  highest_file=""
  while IFS= read -r -d '' old_package; do
    [[ "$(dpkg-deb --field "$old_package" Package)" == "$package_name" ]] || continue
    old_arch="$(dpkg-deb --field "$old_package" Architecture)"
    [[ "$old_arch" == "$package_arch" ]] ||
      fail "$package_name changes architecture from $old_arch to $package_arch; publish a migration package instead."
    old_version="$(dpkg-deb --field "$old_package" Version)"
    if [[ -z "$highest_version" ]] || dpkg --compare-versions "$old_version" gt "$highest_version"; then
      highest_version="$old_version"
      highest_file="$old_package"
    fi
  done < <(find "$tmp/packages" -maxdepth 1 -type f -name '*.deb' -print0)

  if [[ -n "$highest_version" ]]; then
    if dpkg --compare-versions "$package_version" lt "$highest_version"; then
      fail "$package_name $package_version would downgrade the published version $highest_version."
    fi
    if dpkg --compare-versions "$package_version" eq "$highest_version"; then
      if [[ "$(sha256sum "$package_file" | cut -d ' ' -f 1)" == "$(sha256sum "$highest_file" | cut -d ' ' -f 1)" ]]; then
        printf '[publish-aevora-update] %s %s is already published; keeping the existing package.\n' "$package_name" "$package_version"
        continue
      fi
      fail "$package_name $package_version already exists with different contents; increment the Debian package version."
    fi
  fi

  install -m 0644 "$package_file" "$tmp/packages/$(basename "$package_file")"
  new_count=$((new_count + 1))
done < <(find "$tmp/new-packages" -maxdepth 1 -type f -name '*.deb' -print0 | sort -z)
((new_count > 0)) || fail "all supplied packages are already published; no new package versions to deploy."

local_repo="$tmp/repository"
AEVORA_PACKAGE_SOURCE="$tmp/packages" \
AEVORA_REPOSITORY_ROOT="$local_repo" \
AEVORA_GNUPG_HOME="$GNUPG_HOME" \
  bash "$ROOT/scripts/update-aevora-repo.sh"

gpgv --keyring "$PUBLIC_KEYRING" "$local_repo/dists/stable/InRelease" ||
  fail "generated repository signature did not verify with the installed public keyring."

release_id="${VERSION}-$(date -u +%Y%m%dT%H%M%SZ)-$$"
remote_releases_root="${REMOTE_REPO_ROOT}.releases"
remote_release_path="$remote_releases_root/$release_id"
[[ "$remote_releases_root" =~ ^/[A-Za-z0-9._/-]+$ ]] ||
  fail "invalid derived Pi release path."

ssh "${ssh_options[@]}" "$SSH_TARGET" bash -s -- \
  "$remote_releases_root" "$remote_release_path" <<'REMOTE_PREPARE' ||
  fail "could not prepare the Pi release directory; confirm SSH access and write permissions."
set -Eeuo pipefail
releases_root="$1"
release_path="$2"
[[ "$releases_root" =~ ^/[A-Za-z0-9._/-]+$ ]] || exit 2
[[ "$release_path" == "$releases_root/"* ]] || exit 2
mkdir -p "$releases_root"
mkdir "$release_path"
REMOTE_PREPARE
rsync -a -e "ssh -o BatchMode=yes -o StrictHostKeyChecking=yes" -- \
  "$local_repo/" "$SSH_TARGET:$remote_release_path/"

ssh "${ssh_options[@]}" "$SSH_TARGET" bash -s -- \
  "$REMOTE_REPO_ROOT" "$remote_releases_root" "$release_id" <<'REMOTE'
set -Eeuo pipefail
repo_root="$1"
releases_root="$2"
release_id="$3"
release_path="$releases_root/$release_id"

[[ "$repo_root" =~ ^/[A-Za-z0-9._/-]+$ && "$repo_root" != "/" ]] || exit 2
[[ "$releases_root" == "${repo_root}.releases" ]] || exit 2
[[ "$release_id" =~ ^[0-9][A-Za-z0-9.+_~-]*$ ]] || exit 2
[[ -d "$release_path" && -s "$release_path/dists/stable/InRelease" ]] || {
  echo "ERROR: uploaded repository is incomplete." >&2
  exit 1
}
[[ -d "$release_path/pool/main" ]] || {
  echo "ERROR: uploaded repository package pool is missing." >&2
  exit 1
}
[[ ! -e "$repo_root" || -L "$repo_root" ]] || {
  echo "ERROR: refusing to replace a real directory at $repo_root; make the web path absent or a symlink first." >&2
  exit 1
}

install -d "$(dirname "$repo_root")"
next_link="${repo_root}.next.$$"
trap 'rm -f -- "$next_link"' EXIT
ln -s -- "$release_path" "$next_link"
mv -Tf -- "$next_link" "$repo_root"
trap - EXIT
printf 'Active Aevora APT repository: %s -> %s\n' "$repo_root" "$release_path"
REMOTE

printf '\n[publish-aevora-update] Published release %s to %s.\n' "$VERSION" "$SSH_TARGET"
printf '[publish-aevora-update] Installed systems must run apt update before they can see the new package versions.\n'
