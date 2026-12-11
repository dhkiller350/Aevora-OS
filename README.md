# Aevora OS

Aevora OS is a Debian-based Linux operating system. Version 1.0 is a native
Debian 13 (Trixie) amd64 system: a hybrid live ISO built with Debian
live-build, the XFCE desktop, LightDM, APT, ext4, the Calamares installer and
GRUB for both Legacy BIOS and UEFI. It is not a browser-based desktop or a
simulation.

## Build the ISO

On a Debian 13 amd64 machine (physical or VM, not a container) with root,
40 GB free disk and internet access to the official Debian mirrors:

```bash
sudo scripts/install-dependencies.sh   # live-build, xorriso, GRUB, QEMU, OVMF …
sudo scripts/preflight.sh              # host, disk, repository and package checks
sudo scripts/build-iso.sh              # -> iso/dist/Aevora-OS-1.0-amd64.iso + SHA256SUMS
scripts/verify-iso.sh                  # checksum + BIOS/UEFI structure
scripts/test-iso.sh all                # QEMU: BIOS menu, UEFI menu, live boot
```

| Document | Content |
| --- | --- |
| `docs/building.md` | Requirements, profiles, options, outputs and build checks |
| `docs/iso-creation.md` | live-build configuration, boot menu, branding, installer |
| `docs/testing.md` | Test suite, QEMU tests, acceptance checklist and test record |
| `docs/installation.md` | Writing a USB stick, booting and installing |
| `docs/troubleshooting.md` | Build, boot, install and post-install problems |
| `THIRD_PARTY_NOTICES.md` | Licenses of the Debian components |
| `docs/release-hub.md` | Configure the signed Release Hub and update-center package |
| `docs/publishing-updates.md` | Optional self-hosted Pi APT repository |

`scripts/clean-build.sh` removes build state; `scripts/test-qemu.sh` opens the
live desktop in QEMU.

The `full` image now points to the signed Aevora Release Hub APT channel
(`stable`/Debian Trixie). See `docs/release-hub.md` for package publishing and
the hardened update-center package. A separate
`scripts/publish-aevora-update.sh` path remains available for a self-hosted Pi
repository. Neither path turns arbitrary ZIPs into packages or force-installs
updates on client machines.

The default `minimal` profile contains the Debian XFCE desktop with Aevora
branding, the native Aevora Welcome Center and App Center (`native/`), and
standard applications (Thunar, Xfce Terminal, Firefox ESR, Mousepad, Settings,
NetworkManager, Software Updates, Task Manager, File Roller, Galculator,
GNOME Disks, GParted). `AEVORA_PROFILE=full` additionally integrates the
Aevora prototype desktop and local services described below.

## Project goals

- Build on Debian for the final operating system base.
- Keep the operating system work modular so services, native applications, and the user experience can evolve independently.
- Use SQLite for local, embedded databases where persistent state is required.
- Prototype user interfaces with plain HTML, CSS, and JavaScript before promoting stable concepts into native applications.
- Use Python for system services and automation.
- Use C#/.NET for backend components and future native applications.
- Keep the codebase understandable, testable, and suitable for producing a reproducible OS image.

## Repository layout

| Folder | Purpose |
| --- | --- |
| `apps/` | User-facing applications and application prototypes. |
| `services/` | Python-based system services, daemons, and automation. |
| `server/` | C#/.NET backend services and shared server-side components. |
| `database/` | SQLite schemas, migrations, seed data, and database utilities. |
| `iso/` | Debian image configuration, live-build files, installers, and release artifacts. |
| `native/` | Native GTK applications in the image: Aevora Welcome Center and App Center. |
| `scripts/` | Build, development, packaging, and maintenance scripts. |
| `branding/` | Logos, icons, fonts, color references, and other Aevora OS brand assets. |
| `docs/` | Architecture notes, design decisions, contributor guidance, and project documentation. |
| `tests/` | Cross-project tests, integration tests, fixtures, and validation helpers. |

## Technology choices

### Operating system

Aevora OS 1.0 targets Debian 13 (Trixie) amd64. The live-build configuration
and boot/installer settings live in `iso/`; Linux build and test commands live
in `scripts/`. The ISO builder requires a Debian 13 amd64 host with root access.
For the remote GitHub Actions worker, dedicated Debian runner setup, artifact
downloads, and recovery steps, see [`BUILD.md`](BUILD.md) and
[`TROUBLESHOOTING.md`](TROUBLESHOOTING.md).

### Prototype UI

HTML, CSS, and JavaScript are the default tools for quickly exploring desktop surfaces, settings flows, launchers, and other user experiences. Prototypes should remain easy to run and inspect without requiring a native build.

### System services

Python is the default language for background services, hardware/system integration experiments, automation, and early daemon implementations.

### Backend and native applications

C#/.NET is the default direction for backend services that need a strongly typed application layer and for future native Aevora applications. Shared contracts and platform abstractions should be kept separate from individual apps.

### Storage

SQLite is the default local database. Schemas and migrations belong in `database/`; applications and services should access it through a small, explicit data layer rather than scattering SQL throughout the codebase.

## Development principles

1. Prefer real Linux capabilities and Debian packaging over simulated operating-system behavior.
2. Keep services independently runnable and observable.
3. Prototype the experience before committing to a native implementation.
4. Treat data schemas and migrations as versioned project assets.
5. Add tests alongside system-critical behavior, especially installers, services, and persistence.
6. Do not remove existing workspace files without an explicit migration plan.

## Prototype development (full profile)

For a complete local setup of the browser prototypes and services:

```bash
./setup.sh
./start.sh
```

Then open `http://127.0.0.1:4173/apps/desktop/index.html`.

Run the full local verification pass with:

```bash
./test.sh
```

The optional Aevora Server target (full profile only) is `http://10.0.0.7:8080`, configured in
`.env.example` and in Settings → Server. The Raspberry Pi is used only for
Aevora health, app metadata, updates, packages, repositories, and ISO files.
It is not a normal internet gateway, and no SSH password is stored by this
project.

### Boot audio

Aevora includes an original eight-second startup identity at
`branding/aevora-boot-menu.ogg`. The browser boot splash attempts playback and
shows a play/mute control when browser autoplay rules require user interaction.
The Debian image plays the same cue through the XFCE autostart audio session,
after the operating system has handed control to the desktop. Firmware and
bootloader menus cannot reliably provide OS-owned audio before that point.

To disable the native startup cue, set `AEVORA_BOOT_AUDIO_ENABLED=0` in
`/etc/default/aevora`. Missing audio hardware or an unavailable sound session
never blocks startup.

### Live hardware telemetry

`services/system-telemetry/telemetry.py` is the read-only hardware boundary for
the optional full profile. It reports current time, battery, CPU, memory, temperatures,
storage, network, uptime, firmware, Secure Boot, TPM, and EFI boot entries
from Linux `/proc` and `/sys` sources. The service returns unavailable states
when a host does not expose a capability; it does not invent values.

This repository contains the complete source and live-build configuration.
Creating and boot-testing a real ISO requires a privileged Debian 13 amd64
machine; see `docs/building.md`.

Add new work to the folder that matches its responsibility and document meaningful architectural decisions in `docs/`.

When building the Debian image, keep source configuration and scripts under version control in `iso/`; generated images and temporary build output should not be committed unless they are intentionally released assets.

## Version

**Aevora OS 1.0** (Debian 13 Trixie, amd64)

## Status

The ISO build, branding, installer integration, native applications and test
scripts are complete in source. No ISO has been built or boot-tested yet: the
development workspace cannot run live-build. See the test record in
`docs/testing.md`. In the full profile, the desktop, launcher, search, Settings, Files, App Center, native NetworkManager/BlueZ/PipeWire boundaries, SQLite services, and Debian Trixie image scaffolds are connected. See `docs/integration-status.md` for the exact boundary between working behavior and hardware-dependent Linux work.

## Current prototypes

### Desktop and launcher

`apps/desktop/` contains a browser-runnable Aevora desktop prototype with a layered wallpaper, system bar, taskbar, clock, status icons, launcher, desktop icons, notifications, dialogs, and movable application windows. Windows support dragging, close, minimize, maximize, and restore.

Applications are defined once in `apps/registry.json`. The desktop launcher, desktop icons, and window entry points all read from that registry.

### Search

`apps/search/` contains the Aevora Search client. It searches real local index records for applications, files, settings, and commands.

`services/search-indexer/` provides the SQLite FTS5 HTTP service. Start it with:

```bash
python3 services/search-indexer/search_indexer.py
```

The search client deliberately shows an offline or empty state when the indexer is unavailable or no real records match. It does not use fake search results.

## Security baseline

`services/security/` contains the reviewed five-layer security plan and Debian/Ubuntu-ready configuration for nftables, Fail2ban, auditd, AppArmor, and encryption tooling. Run `scripts/security-audit.sh` to check a host without changing it. The privileged installer requires an explicit `scripts/setup-security-tools.sh --apply` and is not run automatically in Replit.