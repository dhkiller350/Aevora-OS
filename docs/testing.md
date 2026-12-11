# Testing Aevora OS

Run the Python unit tests and syntax checks:

```bash
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 -m compileall -q scripts services tests
```

The `host-test-suite` continuous validation runs the full unittest discovery
command above on an unprivileged host. Its verbose output is preserved in the
validation result, including the failing test and traceback when a regression
occurs. It does not require live-build, root privileges, QEMU, or generated ISO
artifacts.

The host-side local service smoke test starts Search, Settings, Files, and App
Center with temporary databases, roots, and package metadata, then checks their
health and primary read endpoints:

```bash
python3 -m unittest tests.test_local_services -v
```

This catches regressions in the four localhost service contracts before an
image is built. It complements, and does not replace, the guest validation
below: only the Debian/KVM pass exercises the built image, desktop session,
packaged services, and their behavior inside the real guest.

The UI is browser-run static assets. Open `apps/desktop/index.html` through a local static server, then verify the launcher, window controls, settings service connection, file operations, native hardware status panels, and App Center package boundary. The desktop must show an offline/empty state rather than inventing data when a service is not running.

## Native application tests

```bash
python3 -m unittest tests.test_native_apps -v
```

These cover the GTK-free logic of the Aevora Welcome Center and App Center:
os-release parsing, live-session detection, hardware summary from `/proc` and
`/sys`, catalog validation, and that App Center passes package names to
`pkexec apt-get` as arguments rather than shell text.

## Build tooling tests

`tests/test_build_iso.py` and `tests/test_release_tooling.py` run the real
`build-iso.sh`, `preflight.sh` and `verify-iso.sh` with stand-in commands for
`lb`, `xorriso`, `curl` and `dpkg`. They prove the order of the gates, the
minimal and full profile staging, release-file names, removal of stale outputs
after failures or interruptions, host refusal messages, and BIOS+UEFI
structure checks. **They do not build or boot an ISO.**

## ISO verification and boot tests (Debian host)

After `sudo scripts/build-iso.sh` on a Debian 13 amd64 host:

```bash
scripts/verify-iso.sh            # SHA256SUMS + ISO structure
scripts/test-iso.sh all          # automated: BIOS menu, UEFI menu, live boot to login prompt
scripts/test-iso.sh live         # interactive: live desktop
scripts/test-iso.sh install      # interactive: Calamares install to a 25 GB virtual disk
scripts/test-iso.sh disk         # interactive: boot the installed disk
FIRMWARE=uefi scripts/test-iso.sh install   # the same in UEFI mode
FIRMWARE=uefi scripts/test-iso.sh disk
```

| Mode | How the result is decided |
| --- | --- |
| `bios` | SeaBIOS boots the ISO; PASS when "Try Aevora OS" appears on the serial console (GRUB mirrors its menu there). |
| `uefi` | OVMF (`OVMF_CODE_4M.fd`) boots the ISO; same check. |
| `smoke` | The ISO's kernel and initrd boot with `console=ttyS0`; PASS when a login prompt appears, proving the live root file system mounted and systemd reached its targets. |
| `live`, `install`, `disk` | A QEMU window opens. After you close it, you type `pass` or `fail`. Without an answer the result is recorded as NOT RUN. |

Each run writes `iso/logs/test-<UTC time>-<pid>/results.txt` with the ISO
hash, QEMU version, acceleration (KVM or TCG) and one line per check, plus the
serial logs. Without `/dev/kvm` the tests use software emulation with a longer
timeout.

### Manual acceptance checklist

Run in `live` and again after `install` + `disk`, for BIOS and UEFI:

1. GRUB shows the Aevora background and the Try / Install / Hardware Test /
   Advanced Options entries.
2. The Plymouth splash shows the Aevora artwork (not on `nomodeset`).
3. The live session logs in automatically as `aevora`; the Welcome Center opens.
4. Firefox, Thunar, Xfce Terminal, Mousepad, Settings, Task Manager, File
   Roller, Galculator, GNOME Disks, GParted and the network applet start.
5. App Center lists the catalog, installs and removes a package after the
   administrator prompt (needs network).
6. "Install Aevora OS" starts Calamares with Aevora branding; installation to
   the blank disk finishes without errors.
7. The installed system boots from the disk, shows the Aevora login screen,
   and `cat /etc/os-release` shows Aevora OS 1.0.
8. `sudo apt update` succeeds against Debian trixie and trixie-security, and
   the software updater opens.

## Test record

### 2026-12-09 — Replit workspace (Ubuntu 24.04 container)

| Check | Result |
| --- | --- |
| `python3 -m unittest discover -s tests -p 'test_*.py'` | PASS (90 tests) |
| `scripts/lint-shell.sh` and `shellcheck` on all new scripts and hooks | PASS |
| `scripts/build-iso.sh --preflight-only .` | PASS |
| ZIP validation, repository URL validation, signed repository integrity and publisher safety checks | PASS (10 focused tests) |
| `scripts/publish-aevora-update.sh --help` | PASS |
| Pi Nginx setup and SSH/rsync publication | NOT RUN – no Pi or SSH target is available in this workspace. |
| `scripts/preflight.sh --host` | Ran. Correctly refused: host is Ubuntu noble, not root, build packages missing. Repository reachability and the check that every image package exists in the real Debian Trixie amd64 indexes: PASS. |
| `scripts/build-iso.sh` (real live-build) | NOT RUN – no root, no live-build, container cannot mount a chroot. |
| `scripts/verify-iso.sh` on a real ISO | NOT RUN – no ISO was built. |
| `scripts/test-iso.sh` (BIOS, UEFI, smoke, install, disk) | NOT RUN – no ISO, no QEMU, no `/dev/kvm`. |

### 2026-12-10 — GRUB and archive-build hardening

| Check | Result |
| --- | --- |
| `python3 -m unittest discover -s tests -p 'test_*.py' -v` | PASS (103 tests) |
| `scripts/lint-shell.sh`, `bash -n`, and `python3 -m compileall -q scripts services tests` | PASS |
| `scripts/build-iso.sh --preflight-only .` | PASS, including service smoke and GRUB package-list conflict checks |
| BIOS/UEFI package separation, early conflict refusal, gzip timestamp fallback and range tests | PASS |
| Real live-build ISO, ISO structure verification and BIOS/UEFI boot/install acceptance | NOT RUN in this environment |

No ISO was produced in this environment and no boot or install result is
claimed. Repeat the build and every boot test on a Debian 13 amd64 host and
add a dated record here with the `results.txt` contents.

