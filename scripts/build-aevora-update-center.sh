#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PACKAGE_ROOT="$ROOT/packaging/aevora-update-center"
OUTPUT_DIR="$ROOT/generated-artifacts"

command -v dpkg-deb >/dev/null 2>&1 || {
  printf '[build-aevora-update-center] ERROR: dpkg-deb is required.\n' >&2
  exit 1
}
[[ -f "$PACKAGE_ROOT/DEBIAN/control" ]] || {
  printf '[build-aevora-update-center] ERROR: package control file is missing.\n' >&2
  exit 1
}

package_name="$(awk -F': ' '$1 == "Package" { print $2 }' "$PACKAGE_ROOT/DEBIAN/control")"
package_version="$(awk -F': ' '$1 == "Version" { print $2 }' "$PACKAGE_ROOT/DEBIAN/control")"
package_arch="$(awk -F': ' '$1 == "Architecture" { print $2 }' "$PACKAGE_ROOT/DEBIAN/control")"
[[ "$package_name" == aevora-update-center && "$package_version" =~ ^[0-9][A-Za-z0-9.+:~_-]*$ && "$package_arch" == all ]] || {
  printf '[build-aevora-update-center] ERROR: package metadata is unexpected.\n' >&2
  exit 1
}

for required in \
  usr/bin/aevora-update-center \
  usr/libexec/aevora-update-center/check-updates \
  usr/lib/systemd/system/aevora-update-center-check.service \
  usr/lib/systemd/system/aevora-update-center.timer; do
  [[ -f "$PACKAGE_ROOT/$required" && ! -L "$PACKAGE_ROOT/$required" ]] || {
    printf '[build-aevora-update-center] ERROR: package file is missing or is a symlink: %s\n' "$required" >&2
    exit 1
  }
done
[[ -x "$PACKAGE_ROOT/usr/bin/aevora-update-center" && -x "$PACKAGE_ROOT/usr/libexec/aevora-update-center/check-updates" ]] || {
  printf '[build-aevora-update-center] ERROR: package command files must be executable.\n' >&2
  exit 1
}

install -d -m 0755 "$OUTPUT_DIR"
output="$OUTPUT_DIR/${package_name}_${package_version}_${package_arch}.deb"
[[ ! -e "$output" ]] || {
  printf '[build-aevora-update-center] ERROR: output already exists; move it before rebuilding: %s\n' "$output" >&2
  exit 1
}
dpkg-deb --build --root-owner-group "$PACKAGE_ROOT" "$output"
printf '[build-aevora-update-center] Built %s\n' "$output"
