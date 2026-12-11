# Third-party notices

Aevora OS 1.0 is built from unmodified packages of Debian 13 (Trixie). Each
package keeps its own license. The authoritative copyright and license text
for every installed package is in `/usr/share/doc/<package>/copyright` on the
live and installed system, and on https://packages.debian.org/trixie/.
Source code for every Debian binary package is available from the Debian
archive (`apt-get source <package>`, or https://sources.debian.org/), which
satisfies the source-offer requirements of the GPL-licensed components.

Debian packages are distributed under licenses that meet the Debian Free
Software Guidelines, except packages from `non-free-firmware`, which are
redistributable firmware with their own terms (see below).

## Main components

The list below names the principal license of each major component for
orientation only; the package `copyright` file is authoritative.

| Component | Debian package(s) | Principal license |
| --- | --- | --- |
| Linux kernel | `linux-image-amd64` | GPL-2.0 |
| GNU GRUB | `grub-pc-bin`, `grub-efi-amd64-bin`, `grub-efi-amd64-signed` | GPL-3.0-or-later |
| shim | `shim-signed` | BSD-2-Clause |
| systemd | `systemd`, `systemd-sysv` | LGPL-2.1-or-later (parts GPL-2.0-or-later) |
| Debian Live | `live-boot`, `live-config`, `live-build` (build host) | GPL-3.0-or-later |
| Calamares | `calamares`, `calamares-settings-debian` | GPL-3.0-or-later |
| Xfce desktop | `xfce4`, `xfce4-goodies`, `thunar`, `xfce4-terminal`, `mousepad`, `xfce4-taskmanager` | GPL-2.0-or-later / LGPL-2.0-or-later |
| LightDM | `lightdm`, `lightdm-gtk-greeter` | GPL-3.0-or-later (libraries LGPL) |
| X.Org | `xorg` and drivers | MIT/X11 |
| Firefox ESR | `firefox-esr` | MPL-2.0 (Mozilla trademarks under Mozilla's policy as packaged by Debian) |
| NetworkManager | `network-manager`, `network-manager-gnome` | GPL-2.0-or-later |
| BlueZ / Blueman | `bluez`, `blueman` | GPL-2.0-or-later |
| PipeWire / WirePlumber | `pipewire`, `wireplumber` | MIT |
| Plymouth | `plymouth` | GPL-2.0-or-later |
| polkit | `polkitd`, `pkexec` | LGPL-2.0-or-later |
| PackageKit and updater | `packagekit`, `gnome-package-updater`, `package-update-indicator` | GPL-2.0-or-later |
| GNOME Disks / GParted | `gnome-disk-utility`, `gparted` | GPL-2.0-or-later |
| File Roller, Galculator | `file-roller`, `galculator` | GPL-2.0-or-later |
| Python and PyGObject | `python3`, `python3-gi` | PSF-2.0 / LGPL-2.1-or-later |
| Themes and icons | `greybird-gtk-theme`, `elementary-xfce-icon-theme`, `adwaita-icon-theme`, `desktop-base` | GPL / LGPL / CC-BY-SA (see each package) |
| Fonts | `fonts-dejavu` | Bitstream Vera license (permissive) |

## Firmware

`firmware-iwlwifi`, `firmware-realtek`, `firmware-atheros`,
`firmware-brcm80211` and `firmware-misc-nonfree` come from Debian's
`non-free-firmware` area. They are redistributable binary firmware under the
vendors' terms in each package's `copyright` file; they are not free software.
Remove them from `iso/config/package-lists/aevora.list.chroot` to build an
image with only DFSG-free software (some Wi-Fi and graphics hardware will then
not work).

## Trademarks

Debian is a registered trademark of Software in the Public Interest, Inc.
Aevora OS is not affiliated with or endorsed by the Debian Project. Firefox is
a trademark of the Mozilla Foundation. Linux is a registered trademark of
Linus Torvalds.

## Aevora components

The Aevora Welcome Center, App Center, build scripts, configuration and the
Aevora artwork in `branding/` were created for this project. The project has
not yet chosen a license for its own code and artwork; until a `LICENSE` file
is added, all rights are reserved by the project owner. Choose a license
before publishing the ISO publicly.
