# Troubleshooting

## Building

Every build keeps complete logs in `iso/logs/build-<UTC time>-<pid>/`. When
`lb build` fails, `build-iso.sh` prints the last live-build stage and a hint.

| Message | Cause and fix |
| --- | --- |
| `unsupported build host` | Build on Debian 13 (trixie) amd64. Ubuntu, Debian 12, Kali and containers are not supported. A full VM is the recommended Windows-hosted option; WSL2 must permit chroot mounts and loop devices. |
| `live-build needs root` | Run with `sudo`. |
| `missing build packages: …` | `sudo scripts/install-dependencies.sh` |
| `the build needs at least 40 GB` | Free space on the disk holding the project, or move the project to a larger disk. |
| `cannot download …/InRelease` | No network, proxy or firewall blocking, or a bad `AEVORA_MIRROR`. Test with `curl -I http://deb.debian.org/debian/dists/trixie/InRelease`. |
| `packages not found in Debian Trixie amd64: …` | A package in `iso/config/package-lists/` was renamed or removed in Debian. Search with `apt-cache search` or packages.debian.org and update the list. |
| `package-list conflict check failed` | Do not put `grub-pc` and a UEFI GRUB package in the same install transaction. The BIOS and UEFI offline package lists are intentionally separate; keep that separation. |
| `SOURCE_DATE_EPOCH ... exceeds gzip's 32-bit timestamp limit` | Choose a Unix timestamp between 0 and 4294967295. An extracted ZIP without Git history automatically uses the fixed 2000-01-01 timestamp. |
| `Last live-build stage: bootstrap` | debootstrap failed: mirror unreachable, clock wrong (signature "not valid yet") or `debian-archive-keyring` missing. |
| `Last live-build stage: chroot_install-packages` / `package-lists` | A package failed to install inside the chroot. Search `lb-build.log` for `E:` lines. |
| `Last live-build stage: binary_linux-image` | The kernel was not installed. `linux-image-amd64` must be in the package list. |
| `Last live-build stage: binary_grub…` / `binary_iso` | Missing `grub-pc-bin`, `grub-efi-amd64-bin`, `mtools`, `dosfstools` or `xorriso` on the host. |
| `filesystems are still mounted below iso/build` | A previous build was interrupted. `sudo scripts/clean-build.sh` unmounts and removes it. |
| `no UEFI boot image in the El Torito catalog` | live-build did not create the EFI image; check `--bootloaders grub-pc,grub-efi` and `grub-efi-amd64-bin`. |
| `NOTE: unicode.pf2 not found` | Install `grub-common` on the host for the graphical boot menu; the text menu still works. |
| `E: … Release file … is not valid yet` | Fix the host clock (`timedatectl`). |
| `debootstrap … Permission denied` / `mount: … not permitted` | You are in a container or on a `noexec`/`nodev` file system. Use a VM or physical Debian host and a normal ext4 directory. |

## Booting

| Problem | Fix |
| --- | --- |
| USB stick not listed in the boot menu | Re-write it with `dd` or Etcher (not a file copy). Try another USB port. On UEFI, disable "Fast Boot". |
| Black screen after "Try Aevora OS" | Advanced Options → *safe graphics* (`nomodeset`). |
| Boot stops with messages | Advanced Options → *show boot messages* and note the last lines. |
| Secure Boot violation | Disable Secure Boot in the firmware settings (Advanced Options → UEFI Firmware Settings) and report the computer model. |
| Very slow from DVD/USB | Advanced Options → *load into RAM* (needs about 4 GB RAM). |

## Installing

| Problem | Fix |
| --- | --- |
| Installer does not start | Run `calamares-install-debian` in a terminal to see the error. |
| "Bootloader installation failed" | Make sure you booted the installer in the same firmware mode (BIOS or UEFI) you want. UEFI needs an EFI system partition (FAT32, about 512 MB, flag `boot,esp`). |
| Installed system does not boot (UEFI) | In the firmware boot menu choose the "debian" entry. |
| Other operating system missing from GRUB | `sudo update-grub` after enabling `GRUB_DISABLE_OS_PROBER=false` in `/etc/default/grub`. |
| Installer log | `/var/log/installer/` on the installed system, or `~/.cache/calamares/session.log` in the live session. |

## After installation

| Problem | Fix |
| --- | --- |
| No Wi-Fi | Check `rfkill list`; some adapters need firmware not in the image — `sudo apt install firmware-linux-nonfree` (or the specific `firmware-*` package) with a wired connection. |
| App Center "Authorization was cancelled or denied" | The account must be an administrator (member of `sudo`), and the password prompt must be accepted. |
| `apt update` signature errors | Fix the clock; do not disable signature checking. |
| Welcome Center keeps opening | Untick "Show this window at startup" (stored as `~/.config/aevora/welcome-hidden`). |
