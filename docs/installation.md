# Installing Aevora OS 1.0

## Requirements

- 64-bit (amd64) PC with Legacy BIOS or UEFI firmware
- 2 GB RAM (4 GB recommended)
- 20 GB disk space (25 GB or more recommended)
- A USB stick of 4 GB or more, or a DVD

## 1. Check the download

Put `Aevora-OS-1.0-amd64.iso` and `SHA256SUMS` in the same folder:

```bash
sha256sum -c SHA256SUMS
```

It must print `Aevora-OS-1.0-amd64.iso: OK`. If a `SHA256SUMS.asc` signature
is provided, verify it with the project's release public key
(`gpg --verify SHA256SUMS.asc SHA256SUMS`) after checking the key fingerprint
through a trusted channel.

## 2. Write a USB stick

**This erases the USB stick.**

Linux (replace `/dev/sdX` with the whole USB device, not a partition; check it
with `lsblk`):

```bash
sudo dd if=Aevora-OS-1.0-amd64.iso of=/dev/sdX bs=4M status=progress conv=fsync
```

Windows or macOS: use balenaEtcher, Rufus (choose "DD image" mode) or
GNOME Disks "Restore Disk Image". The ISO is a hybrid image, so it is written
as-is; do not extract it to a FAT stick.

## 3. Boot

Open the firmware boot menu (often F12, F11, F10, Esc or F8) and select the USB
stick. In UEFI mode choose the "UEFI: …" entry.

The Aevora boot menu offers:

- **Try Aevora OS** – the live desktop; nothing on the computer changes.
- **Install Aevora OS** – the live desktop, then the installer opens.
- **Hardware Test** – the live desktop with the hardware summary (processor,
  memory, firmware mode, disks, network, graphics).
- **Advanced Options** – safe graphics (`nomodeset`), load into RAM, show boot
  messages, serial console, and (UEFI) firmware settings.

Secure Boot: Aevora uses Debian's Microsoft-signed shim and Debian-signed GRUB
and kernel, so it is expected to boot with Secure Boot enabled on firmware that
trusts the Microsoft UEFI CA. This has not been verified on hardware for 1.0;
if the firmware refuses, disable Secure Boot or report the model.

## 4. Install

Start **Install Aevora OS** from the desktop or the Welcome Center. The
installer (Calamares) asks for:

1. Language and location (time zone)
2. Keyboard layout
3. Partitioning: *Erase disk* (optionally with encryption), *Install
   alongside* another system, *Replace a partition*, or *Manual partitioning*.
   The default file system is ext4. UEFI systems need an EFI system partition;
   the automatic options create one.
4. Your name, user name, computer name and password
5. Summary – nothing is written before you confirm here.

The bootloader (GRUB) is installed for the firmware mode you booted in:
UEFI-booted media installs the UEFI bootloader, BIOS-booted media installs
the BIOS bootloader. Boot the installer in the mode you want the installed
system to use.

Restart when the installer finishes and remove the USB stick.

## 5. After installation

- The Welcome Center opens at first login; untick "Show this window at
  startup" to hide it.
- Updates: open **Software Updates** or run
  `sudo apt update && sudo apt full-upgrade`. Updates come from Debian 13
  (trixie), trixie-updates and trixie-security.
- More applications: **Aevora App Center** (curated Debian packages) or
  `sudo apt install <package>`.
- Firmware boot entries are listed as "debian" because Aevora uses Debian's
  signed bootloader packages; see `docs/iso-creation.md`.

See `docs/troubleshooting.md` if something does not work.
