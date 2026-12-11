# Building Aevora OS 1.0

Aevora OS 1.0 is a Debian 13 (Trixie) amd64 live and installable system with
the XFCE desktop, LightDM, the Calamares installer and GRUB for both Legacy
BIOS and UEFI. The ISO is built with Debian `live-build` from the
configuration in `iso/config/`.

## What you need

| Requirement | Why |
| --- | --- |
| Debian 13 (trixie) amd64, physical machine or full VM | live-build runs Debian tools in a chroot and mounts `/proc`, `/sys` and `/dev/pts`. Most containers cannot do this. WSL2 is supported only when its kernel and configuration permit the required mounts and loop devices; a full Debian VM is the safer Windows-hosted option. |
| root (`sudo`) | debootstrap, chroot and mounts need root. |
| 40 GB free disk under the project folder | chroot, package cache, squashfs and ISO. |
| 4 GB RAM or more | squashfs compression. |
| Internet access to `deb.debian.org` and `security.debian.org` | all packages come from the official Debian archive. |
| KVM (`/dev/kvm`) for testing | QEMU boot tests are slow without it. |

An extracted source ZIP does not need Git history. The build uses the latest
commit timestamp when available; otherwise it uses the fixed Unix timestamp
`946684800` (2000-01-01). `SOURCE_DATE_EPOCH` is checked against gzip's
32-bit timestamp range before build staging.

The build does **not** use private IP addresses, the Aevora Raspberry Pi
server or any repository other than Debian's. APT signature verification stays
on (`--apt-secure true`); no source is marked `trusted=yes`.

## Steps

```bash
# 1. Get the source (from Git or the source archive) and enter it.
cd aevora-os

# 2. Install build and test tools from Debian.
sudo scripts/install-dependencies.sh

# 3. Check the source and the build host. Fix every FAIL line it prints.
sudo scripts/preflight.sh

# 4. Build the minimal Aevora OS image (default profile).
sudo scripts/build-iso.sh

# 5. Verify checksums and ISO structure, then boot-test it.
scripts/verify-iso.sh
scripts/test-iso.sh all
```

A first build usually takes 20–60 minutes depending on mirror speed and CPU.

## Outputs

`iso/dist/` after a successful build:

| File | Content |
| --- | --- |
| `Aevora-OS-1.0-amd64.iso` | Hybrid ISO: boots from DVD or USB, BIOS and UEFI. |
| `SHA256SUMS` | SHA-256 of the ISO (`cd iso/dist && sha256sum -c SHA256SUMS`). |
| `SHA256SUMS.asc` | Only when `RELEASE_SIGNING_KEY` is set. |
| `Aevora-OS-1.0-amd64.build-info.txt` | Version, profile, mirrors, source revision, live-build version, `SOURCE_DATE_EPOCH`. |
| `Aevora-OS-1.0-amd64.build.log` | Complete `lb build` output. |

Every build also keeps its complete logs in `iso/logs/build-<UTC time>-<pid>/`
(`lb-config.log`, `lb-build.log`), including failed builds. Release files in
`iso/dist/` are deleted whenever a build fails or is interrupted, so a stale
ISO never looks current.

## Build profiles

| `AEVORA_PROFILE` | Content |
| --- | --- |
| `minimal` (default) | Debian XFCE desktop, Aevora branding (boot menu, splash, login screen, wallpaper, theme, icons, os-release, installer), Aevora Welcome Center, Aevora App Center, Calamares, and the standard applications listed below. No Aevora background services. |
| `full` | Everything in `minimal` plus the original Aevora browser desktop and local Python services under `/opt/aevora`, their systemd units, polkit rules and privileged helpers. |

Build the minimal image first and confirm it boots and installs. Then build the
full profile:

```bash
sudo env AEVORA_PROFILE=full scripts/build-iso.sh
```

The full profile uses the signed Release Hub repository for `stable`/Trixie.
The repository source is included only when its pinned public keyring
`includes.chroot/usr/share/keyrings/aevora-archive-keyring.gpg` is present.
Without the key the source is left out and the build prints a NOTE.

## Applications in the image

| Need | Application (Debian package) |
| --- | --- |
| Welcome and hardware summary | Aevora Welcome Center (`native/`) |
| Software catalog | Aevora App Center (`native/`, installs Debian packages through `pkexec apt-get`) |
| File manager | Thunar |
| Terminal | Xfce Terminal |
| Web browser | Firefox ESR |
| Text editor | Mousepad |
| Settings | Xfce Settings Manager |
| Network | NetworkManager with nm-applet / nm-connection-editor |
| Software updates | GNOME Package Updater (`gpk-update-viewer`) and package-update-indicator over PackageKit |
| System monitor | Xfce Task Manager |
| Archive manager | File Roller (with the Thunar archive plugin) |
| Calculator | Galculator |
| Disk tools | GNOME Disks and GParted |
| Installer | Calamares with Debian's settings and Aevora branding |

## Options

| Variable | Default | Purpose |
| --- | --- | --- |
| `AEVORA_PROFILE` | `minimal` | `minimal` or `full`. |
| `AEVORA_MIRROR` | `http://deb.debian.org/debian` | Debian mirror (APT signatures are still checked). |
| `AEVORA_SECURITY_MIRROR` | `http://security.debian.org/debian-security` | Security mirror. |
| `AEVORA_REPOSITORY_URI` | `https://aevora-release-hub.replit.app/api/apt/stable/` | Optional repository URI for the staged `full` profile. Public hosts must use HTTPS. |
| `AEVORA_REPOSITORY_SUITE` | `trixie` | APT suite for the selected repository. Use `stable` for the local Pi repository. |
| `AEVORA_REPOSITORY_KEYRING` | `/usr/share/keyrings/aevora-archive-keyring.gpg` | Keyring path inside the image. Use `aevora-pi-archive-keyring.gpg` for the self-hosted Pi repository. |
| `AEVORA_MIN_FREE_GB` | `40` | Disk space requirement (printed as an override when set). |
| `SOURCE_DATE_EPOCH` | latest Git commit time, or fixed `946684800` for source archives | Validated to gzip's unsigned 32-bit timestamp range; the ZIP build does not require Git history. |
| `RELEASE_SIGNING_KEY` | unset | GPG key ID used to sign `SHA256SUMS`. The private key stays in the builder's GPG keyring. |

## Checks that stop a build

`scripts/build-iso.sh` refuses to start, and names the problem, when:

- the host is not Debian 13 trixie, not amd64, or the script is not run as root;
- a build package is missing (`live-build`, `debootstrap`, `xorriso`, `squashfs-tools`, `mtools`, `dosfstools`, GRUB BIOS/EFI binaries, `debian-archive-keyring`, `curl`, `xz-utils`, …);
- less than 40 GB is free;
- the Debian or security repository cannot be reached;
- an image package does not exist in the official Trixie amd64 indexes;
- the kernel, live-boot, GRUB BIOS/EFI or Calamares packages are missing from the package list;
- mutually exclusive BIOS and UEFI GRUB installer packages are requested in
  the same APT transaction; the preflight checks each chroot set and binary
  package list before package-index downloads or live-build;
- the BIOS and UEFI GRUB menus differ, or branding assets are missing or out of sync;
- the Python services fail their syntax check or smoke test;
- filesystems from an interrupted build are still mounted under `iso/build`.

When `lb build` fails, the script prints the last live-build stage (bootstrap,
chroot package installation, kernel, bootloader or ISO creation), a hint and
the log path. After the build, `scripts/verify-iso.sh --structure` checks that
the ISO contains the kernel, initrd, squashfs and EFI loader, has both BIOS and
UEFI El Torito boot images, and that the GRUB menu offers the Aevora entries.

## Cleaning

```bash
sudo scripts/clean-build.sh        # remove iso/build (unmounts leftovers first)
sudo scripts/clean-build.sh --all  # also remove iso/dist
```

Logs in `iso/logs/` are kept.

## Reproducibility check

```bash
sudo env SOURCE_DATE_EPOCH="$(git log -1 --format=%ct)" scripts/build-iso.sh --reproducibility-check
```

This builds twice from clean copies and compares the ISO hashes. Debian live
images are not guaranteed to be bit-for-bit reproducible; a mismatch is
reported with the first differing byte and both logs.

## Development services (full profile)

The Python services of the full profile can run on any Linux host:

```bash
python3 services/search-indexer/search_indexer.py
python3 services/config/configuration.py
python3 services/file-manager/file_manager.py
python3 services/package-manager/installer.py
```

See `docs/testing.md` for the test suite and `docs/installation.md` for
installing the built image.
