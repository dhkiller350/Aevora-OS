# How the Aevora OS ISO is put together

`scripts/build-iso.sh` copies `iso/config/` to `iso/build/config/`, adds the
generated parts, and runs Debian `live-build` (`lb config` + `lb build`).
`iso/config/` itself is never modified by a build.

## live-build configuration

| Setting | Value |
| --- | --- |
| Distribution | `trixie`, amd64, kernel flavour `amd64` |
| Archive areas | `main contrib non-free-firmware` |
| Repositories | trixie, trixie-updates, trixie-security (official mirrors) |
| APT | `--apt-secure true` (signatures verified), recommends enabled |
| Image | `iso-hybrid` (DVD and USB) |
| Bootloaders | `grub-pc,grub-efi` – GRUB for Legacy BIOS and UEFI |
| Installer pool | `--debian-installer live` so the ISO carries the bootloader packages Calamares installs offline |
| Volume | `AEVORA_1_0` |

## Source layout

| Path | Purpose |
| --- | --- |
| `package-lists/aevora.list.chroot` | Packages installed into the live system (kernel, live-boot, XFCE, LightDM, Calamares, applications, firmware, GRUB). |
| `package-lists/installer.list.binary` | Shared packages placed in the ISO's offline package pool: `efibootmgr`, `cryptsetup`, `cryptsetup-initramfs`, `keyutils`. |
| `package-lists/installer-grub-bios.list.binary` | BIOS installer package `grub-pc`, plus its dependencies, for offline installation. |
| `package-lists/installer-grub-uefi.list.binary` | UEFI installer packages `grub-efi`, `grub-efi-amd64`, `grub-efi-amd64-signed`, and `shim-signed`, plus dependencies. |
| `bootloaders/grub-pc/grub.cfg`, `bootloaders/grub-efi/grub.cfg` | Identical GRUB boot menu for BIOS and UEFI (the build refuses if they differ). |
| `bootloaders/isolinux/` | Old Syslinux menu, kept for reference; not used. |
| `hooks/live/9400-aevora-branding.hook.chroot` | os-release, wallpaper alternative, Plymouth theme, Calamares branding key, installer launcher name. Runs for every profile. |
| `hooks/live/9500-aevora-setup.hook.chroot` | Full-profile service accounts and systemd units. Exits immediately for `minimal`. |
| `includes.chroot/` | Files copied into the live system: wallpapers, Plymouth theme, LightDM greeter, XFCE defaults, Calamares branding, live user settings. |
| `includes.binary/` | Files copied onto the ISO file system. |

The BIOS and UEFI GRUB installer packages are in separate `.list.binary` files.
Debian live-build resolves each binary list in its own download-only APT
transaction, then merges the downloaded packages and generates one offline
repository index on the ISO. This keeps mutually exclusive `grub-pc` and
`grub-efi-amd64` packages available without asking APT to install them together.
Debian's Calamares settings are retained unchanged; the installer selects its
bootloader for the firmware mode in which the live media was started.

Generated at build time:

- `bootloaders/grub-*/aevora-boot-art.png` (menu background) and
  `unicode.pf2` (from the host's `grub-common`; without it GRUB shows the
  same menu in text mode).
- `includes.chroot/etc/aevora/build-profile` (`minimal` or `full`).
- `includes.chroot/usr/lib/aevora/native/`, `usr/bin/aevora-welcome`,
  `usr/bin/aevora-app-center`, their `.desktop` files, the Welcome autostart
  and `usr/share/aevora/catalog.json`.
- For `full` only: `/opt/aevora` with the prototype apps and services.
- For `minimal`, the full-profile units, autostarts, polkit rules, helpers and
  the Aevora APT source are removed from the staged copy.

## Boot menu

| Entry | Kernel options |
| --- | --- |
| Try Aevora OS | `boot=live components quiet splash` |
| Install Aevora OS | adds `aevora.install=1`: the Welcome Center starts Calamares after login |
| Hardware Test | adds `aevora.hardwaretest=1`: the Welcome Center opens its hardware summary |
| Advanced Options → safe graphics | `nomodeset` |
| Advanced Options → load into RAM | `toram` |
| Advanced Options → show boot messages | no `quiet splash` |
| Advanced Options → serial console | `console=ttyS0,115200` |
| Advanced Options → UEFI Firmware Settings | UEFI only |

The menu is mirrored on the first serial port when one exists, which lets
`scripts/test-iso.sh` detect it automatically.

## Branding

| Surface | Source |
| --- | --- |
| Boot menu | `branding/aevora-boot-art.png` behind GRUB |
| Boot splash | Plymouth theme `aevora` |
| Login screen | LightDM GTK greeter with `aevora-lock-wallpaper.png`, Greybird-dark, elementary-Xfce-dark |
| Desktop | `aevora-home-wallpaper.png` (desktop-base alternative and XFCE default), Greybird-dark GTK/xfwm4 theme, elementary-Xfce-dark icons |
| System identity | `/usr/lib/os-release`: `NAME="Aevora OS"`, `VERSION_ID="1.0"`, `ID=aevora`, `ID_LIKE=debian`, `VERSION_CODENAME=trixie` (dpkg-diverted, survives `base-files` upgrades) |
| Installer | Calamares branding `aevora` (logo, welcome image, colours); desktop launcher "Install Aevora OS" |

`branding/` holds the canonical images; the build refuses to run if the copies
in `includes.chroot/` differ.

### Deliberate Debian names

- `GRUB_DISTRIBUTOR="Debian"` and Calamares `bootloaderEntryName: "Debian"`:
  the EFI directory and firmware boot entry stay `debian`, which is where
  Debian's signed shim/GRUB packages write during upgrades. Renaming them
  would risk an unbootable system after a GRUB update. The boot menu still
  shows Aevora artwork; the firmware boot list shows "debian".
- The installed system uses Debian's package repositories and security
  updates. Aevora OS 1.0 is a Debian derivative, not a separate archive.

## Installer

Calamares uses Debian's `calamares-settings-debian` module sequence unchanged
(partitioning, users, locale, keyboard, bootloader, live-user removal). Only
the `branding:` key in `/etc/calamares/settings.conf` is switched to `aevora`
by the branding hook. The build refuses to ship a replacement `settings.conf`.
