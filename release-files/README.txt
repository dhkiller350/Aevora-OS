Aevora OS updated source archive — 2026-12-10

This archive contains the current Aevora OS source, build configuration, tests,
and documentation. It excludes Git/Replit internals, dependencies, caches,
local environment files, uploaded attachments, backups, databases, logs, and
build output. The release-files folder contains the hardened update-center
Debian package and the plain-text system/security overview. The uploaded 1.0.0
package is not included.

This revision separates BIOS and UEFI GRUB installer packages into independent
offline APT package-list transactions, adds a preflight conflict guard, uses a
valid deterministic timestamp when source ZIPs have no Git history, and improves
local-service readiness diagnostics. All 103 host tests and the source preflight
passed. This is not a built or boot-tested ISO.

BUILD ON DEBIAN 13 (TRIXIE) AMD64

Run these commands from the extracted project folder in a privileged Debian
13 amd64 shell. Do not run them in Windows CMD or PowerShell. On Windows, use a
full Debian 13 amd64 virtual machine; WSL2 is suitable only if it supports the
required privileged chroot mounts and loop devices.

  sudo apt update
  sudo scripts/install-dependencies.sh
  sudo scripts/preflight.sh
  sudo scripts/build-iso.sh
  scripts/verify-iso.sh
  scripts/test-iso.sh all
  scripts/test-iso.sh live
  scripts/test-iso.sh install
  scripts/test-iso.sh disk
  FIRMWARE=uefi scripts/test-iso.sh install
  FIRMWARE=uefi scripts/test-iso.sh disk

The default ISO profile is minimal. To build the full profile, use:

  sudo env AEVORA_PROFILE=full scripts/build-iso.sh

The ISO and checksum are written under iso/dist/. The Replit workspace did not
run Debian live-build and did not produce an ISO. Complete the build and the
BIOS/UEFI live/install checks on the Debian host before treating the ISO as
ready for release. The ZIP timestamp fallback is 946684800 (2000-01-01); an
explicit SOURCE_DATE_EPOCH must fit gzip's unsigned 32-bit timestamp range.
