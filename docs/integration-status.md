# Aevora OS integration status

Version: **Aevora OS 1.0** — this page describes the optional `full` profile (Aevora prototype desktop and local services). The default `minimal` image is described in `docs/building.md`.

## Working in the prototype

- Shared dark/light UI tokens and reusable controls.
- Desktop wallpaper, system bar, taskbar, clock, launcher, registry-driven icons, and app windows.
- Window drag, close, minimize, maximize, restore, notifications, and dialogs.
- Central app registry with Search, Settings, Files, and App Center entries.
- SQLite FTS5 search for real project files, registry apps, and Linux `.desktop` files from both standard application directories.
- Search category filters and web handoff to Google, Bing, DuckDuckGo, or Brave Search with local results shown first.
- Central SQLite-backed configuration service and Settings categories.
- Safe file manager operations limited to configured development roots.
- Package metadata validation for version, developer, category, icon, package URL, checksum, and amd64/arm64 support.
- Development-mode package requests fail explicitly when no native signed package source is available; the service never writes a simulated success receipt.
- Bash build, ISO, cleanup, and QEMU test scaffolds with dependency checks.
- Reviewed five-layer Debian/Ubuntu security baseline: nftables, systemd/service isolation, Fail2ban, AppArmor/auditd, and encryption/release-integrity tooling.

## Not yet real Linux functionality

- Hardware-backed accounts, authentication, and permissions.
- Signed APT package installation, display control, and production hardware acceptance.
- System monitor data collection.
- The Release Hub APT source and pinned key are configured for full images; the update-center package is being hardened separately. Hub publishing and client update acceptance have not been run on hardware.
- Signed release publishing, installer customization, and hardware validation.
- Raspberry Pi hardware validation and server service units.
- USB installer automation.
- Security rules are not applied automatically in Replit; host-specific firewall allowlists and key management still need review on real Debian hardware.

These areas are deliberately called out rather than represented with fake data.