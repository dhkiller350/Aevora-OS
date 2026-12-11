#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(realpath -m -- "$(dirname "${BASH_SOURCE[0]}")/..")"
GNUPG_HOME="$(realpath -m -- "${AEVORA_GNUPG_HOME:-/srv/aevora/gnupg}")"
PUBLIC_DIR="$(realpath -m -- "${AEVORA_PUBLIC_KEY_DIR:-/srv/aevora/keys}")"
REPOSITORY_ROOT="$(realpath -m -- "${AEVORA_REPOSITORY_ROOT:-/srv/aevora/repo}")"
IDENTITY="${AEVORA_SIGNING_IDENTITY:-Aevora Repository Signing <repository@aevora.local>}"

for exposed in "$ROOT" "$REPOSITORY_ROOT" "$PUBLIC_DIR"; do
  if [[ "$GNUPG_HOME" == / || "$exposed" == / ||
        "$GNUPG_HOME" == "$exposed" || "$GNUPG_HOME" == "$exposed/"* ||
        "$exposed" == "$GNUPG_HOME/"* ]]; then
    printf 'ERROR: private GPG state must stay outside the project, repository and public key directory: %s\n' "$GNUPG_HOME" >&2
    exit 1
  fi
done

command -v gpg >/dev/null 2>&1 || {
  printf 'ERROR: gpg is required on the trusted repository machine.\n' >&2
  exit 1
}

umask 077
install -d -m 0700 "$GNUPG_HOME"
install -d -m 0755 "$PUBLIC_DIR"

secret_listing="$(gpg --homedir "$GNUPG_HOME" --batch --with-colons --list-secret-keys)"
fingerprint="$(
  printf '%s\n' "$secret_listing" |
    awk -F: -v identity="$IDENTITY" '
      $1 == "sec" { fingerprint = ""; next }
      $1 == "fpr" && fingerprint == "" { fingerprint = $10; next }
      $1 == "uid" && $10 == identity { print fingerprint; exit }
    '
)"

if [[ -z "$fingerprint" ]]; then
  printf 'No Aevora repository key exists. GPG may ask for a private-key passphrase.\n'
  gpg --homedir "$GNUPG_HOME" --quick-generate-key "$IDENTITY" rsa4096 sign 2y
  secret_listing="$(gpg --homedir "$GNUPG_HOME" --batch --with-colons --list-secret-keys)"
  fingerprint="$(
    printf '%s\n' "$secret_listing" |
      awk -F: -v identity="$IDENTITY" '
        $1 == "sec" { fingerprint = ""; next }
        $1 == "fpr" && fingerprint == "" { fingerprint = $10; next }
        $1 == "uid" && $10 == identity { print fingerprint; exit }
      '
  )"
fi

[[ "$fingerprint" =~ ^[0-9A-Fa-f]{40}$ ]] || {
  printf 'ERROR: unable to identify the repository signing key.\n' >&2
  exit 1
}

public_armor="$(mktemp "$PUBLIC_DIR/.aevora-public.asc.XXXXXX")"
public_keyring="$(mktemp "$PUBLIC_DIR/.aevora-keyring.gpg.XXXXXX")"
trap 'rm -f -- "$public_armor" "$public_keyring"' EXIT

gpg --homedir "$GNUPG_HOME" --batch --armor --export "$fingerprint" >"$public_armor"
gpg --homedir "$GNUPG_HOME" --batch --export "$fingerprint" >"$public_keyring"
[[ -s "$public_armor" && -s "$public_keyring" ]] || {
  printf 'ERROR: public-key export failed.\n' >&2
  exit 1
}

install -m 0644 "$public_armor" "$PUBLIC_DIR/aevora-public.asc"
install -m 0644 "$public_keyring" "$PUBLIC_DIR/aevora-pi-archive-keyring.gpg"

printf 'Aevora public key: %s\n' "$PUBLIC_DIR/aevora-public.asc"
printf 'Pi APT binary keyring: %s\n' "$PUBLIC_DIR/aevora-pi-archive-keyring.gpg"
printf 'Fingerprint: %s\n' "$fingerprint"
printf 'Copy ONLY the binary keyring to:\n  %s\n' \
  "$ROOT/iso/config/includes.chroot/usr/share/keyrings/aevora-pi-archive-keyring.gpg"
printf 'Private key material remains in %s and must never be copied into this project.\n' "$GNUPG_HOME"