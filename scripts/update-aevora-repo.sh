#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(realpath -m -- "$(dirname "${BASH_SOURCE[0]}")/..")"
PACKAGE_SOURCE="$(realpath -m -- "${AEVORA_PACKAGE_SOURCE:-/srv/aevora/packages}")"
REPOSITORY_ROOT="$(realpath -m -- "${AEVORA_REPOSITORY_ROOT:-/srv/aevora/repo}")"
GNUPG_HOME="$(realpath -m -- "${AEVORA_GNUPG_HOME:-/srv/aevora/gnupg}")"
SIGNING_IDENTITY="${AEVORA_SIGNING_IDENTITY:-Aevora Repository Signing <repository@aevora.local>}"
SUITE="stable"
COMPONENT="main"
ARCHITECTURE="amd64"

for exposed in "$ROOT" "$REPOSITORY_ROOT"; do
  if [[ "$GNUPG_HOME" == / || "$exposed" == / ||
        "$GNUPG_HOME" == "$exposed" || "$GNUPG_HOME" == "$exposed/"* ||
        "$exposed" == "$GNUPG_HOME/"* ]]; then
    printf 'ERROR: private GPG state must stay outside the project and repository web root: %s\n' "$GNUPG_HOME" >&2
    exit 1
  fi
done
if [[ "$REPOSITORY_ROOT" == / || "$REPOSITORY_ROOT" == "$ROOT" ||
      "$ROOT" == "$REPOSITORY_ROOT/"* ||
      "$PACKAGE_SOURCE" == "$REPOSITORY_ROOT" ||
      "$PACKAGE_SOURCE" == "$REPOSITORY_ROOT/"* ]]; then
  printf 'ERROR: unsafe repository destination: %s\n' "$REPOSITORY_ROOT" >&2
  exit 1
fi

for command in apt-ftparchive dpkg-deb dpkg-scanpackages gpg gzip; do
  command -v "$command" >/dev/null 2>&1 || {
    printf 'ERROR: required command is unavailable: %s\n' "$command" >&2
    exit 1
  }
done

[[ -d "$PACKAGE_SOURCE" ]] || {
  printf 'ERROR: approved package directory does not exist: %s\n' "$PACKAGE_SOURCE" >&2
  exit 1
}

secret_listing="$(gpg --homedir "$GNUPG_HOME" --batch --with-colons --list-secret-keys)"
fingerprint="$(
  printf '%s\n' "$secret_listing" |
    awk -F: -v identity="$SIGNING_IDENTITY" '
      $1 == "sec" { fingerprint = ""; next }
      $1 == "fpr" && fingerprint == "" { fingerprint = $10; next }
      $1 == "uid" && $10 == identity { print fingerprint; exit }
    '
)"
[[ "$fingerprint" =~ ^[0-9A-Fa-f]{40}$ ]] || {
  printf 'ERROR: Aevora repository signing key is unavailable. Run setup-aevora-repo-key.sh first.\n' >&2
  exit 1
}

install -d "$(dirname "$REPOSITORY_ROOT")"
[[ ! -L "$REPOSITORY_ROOT" ]] || {
  printf 'ERROR: repository destination must not be a symlink: %s\n' "$REPOSITORY_ROOT" >&2
  exit 1
}
if [[ -e "$REPOSITORY_ROOT" ]]; then
  [[ -d "$REPOSITORY_ROOT" ]] || {
    printf 'ERROR: repository destination is not a directory: %s\n' "$REPOSITORY_ROOT" >&2
    exit 1
  }
  if [[ -n "$(find "$REPOSITORY_ROOT" -mindepth 1 -maxdepth 1 -print -quit)" &&
        ( ! -d "$REPOSITORY_ROOT/dists/$SUITE/$COMPONENT/binary-$ARCHITECTURE" ||
          ! -d "$REPOSITORY_ROOT/pool/main" ) ]]; then
    printf 'ERROR: refusing to replace a nonempty directory without an Aevora repository layout: %s\n' "$REPOSITORY_ROOT" >&2
    exit 1
  fi
fi

staging="$(mktemp -d "${REPOSITORY_ROOT%/*}/.aevora-repo.XXXXXX")"
trap 'rm -rf -- "$staging"' EXIT
install -d "$staging/pool/main" "$staging/dists/$SUITE/$COMPONENT/binary-$ARCHITECTURE"

package_count=0
while IFS= read -r -d '' deb; do
  package="$(dpkg-deb --field "$deb" Package)"
  [[ "$package" =~ ^[a-z0-9][a-z0-9+.-]{0,127}$ ]] || {
    printf 'ERROR: unsafe Debian package name in %s\n' "$deb" >&2
    exit 1
  }
  package_arch="$(dpkg-deb --field "$deb" Architecture)"
  if [[ "$package_arch" != "$ARCHITECTURE" && "$package_arch" != all ]]; then
    printf 'ERROR: unsupported architecture %s in %s (repository is %s)\n' "$package_arch" "$deb" "$ARCHITECTURE" >&2
    exit 1
  fi
  section="${package:0:1}"
  install -d "$staging/pool/main/$section/$package"
  install -m 0644 "$deb" "$staging/pool/main/$section/$package/$(basename "$deb")"
  package_count=$((package_count + 1))
done < <(find "$PACKAGE_SOURCE" -maxdepth 1 -type f -name '*.deb' -print0 | sort -z)

(( package_count > 0 )) || {
  printf 'ERROR: no approved .deb packages were found in %s\n' "$PACKAGE_SOURCE" >&2
  exit 1
}

(
  cd "$staging"
  packages_path="dists/$SUITE/$COMPONENT/binary-$ARCHITECTURE/Packages"
  dpkg-scanpackages --multiversion pool /dev/null >"$packages_path"
  gzip -n -9 -c "$packages_path" >"$packages_path.gz"
  apt-ftparchive \
    -o APT::FTPArchive::Release::Origin="Aevora" \
    -o APT::FTPArchive::Release::Label="Aevora Repository" \
    -o APT::FTPArchive::Release::Suite="$SUITE" \
    -o APT::FTPArchive::Release::Codename="$SUITE" \
    -o APT::FTPArchive::Release::Architectures="$ARCHITECTURE" \
    -o APT::FTPArchive::Release::Components="$COMPONENT" \
    release "dists/$SUITE" >"dists/$SUITE/Release"
  gpg --homedir "$GNUPG_HOME" --batch --yes --local-user "$fingerprint" \
    --detach-sign --armor --output "dists/$SUITE/Release.gpg" "dists/$SUITE/Release"
  gpg --homedir "$GNUPG_HOME" --batch --yes --local-user "$fingerprint" \
    --clearsign --output "dists/$SUITE/InRelease" "dists/$SUITE/Release"
)

if [[ -e "$REPOSITORY_ROOT" ]]; then
  backup="$(mktemp -d "${REPOSITORY_ROOT%/*}/.aevora-repo-backup.XXXXXX")"
  rmdir -- "$backup"
  mv -T -- "$REPOSITORY_ROOT" "$backup"
  if ! mv -T -- "$staging" "$REPOSITORY_ROOT"; then
    mv -T -- "$backup" "$REPOSITORY_ROOT"
    printf 'ERROR: repository publication failed; restored previous repository.\n' >&2
    exit 1
  fi
  printf 'Previous repository retained at %s\n' "$backup"
else
  mv -T -- "$staging" "$REPOSITORY_ROOT"
fi
printf 'Published %d signed package(s) to %s\n' "$package_count" "$REPOSITORY_ROOT"