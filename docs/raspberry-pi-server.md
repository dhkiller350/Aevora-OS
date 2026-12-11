# Raspberry Pi server

The signed Release Hub is the default APT source for the full image. A Pi can
still host a private, self-managed repository as an alternative. It is not the
recommended machine for building amd64 ISOs. A Raspberry Pi 3B+ has 1 GB RAM;
amd64 emulation is slow and build-heavy.

## APT update server

For the optional self-hosted Pi route, follow `publishing-updates.md` to:

1. Install a supported Raspberry Pi OS/Debian image (32-bit or 64-bit) and
   create a dedicated `aevora` deployment account.
2. Run `sudo scripts/setup-aevora-repo-server.sh` on the Pi. It installs
   Nginx/rsync and serves a read-only `/repo/` route on port 8080.
3. Use key-based SSH from the trusted publisher machine. The signing private
   key stays on that machine; only signed repository files are copied to Pi.
4. Restrict port 8080 to the LAN/VPN. Do not expose plain HTTP or SSH directly
   to the internet. Public downloads need a domain with HTTPS.
5. Keep repository storage on a USB SSD where possible and back it up.

The active repository is a symlink to a versioned directory. Publishing a new
release does not delete the previous release. Clients see updates after
`apt update` and can install them through APT/Software Updates; publishing
does not remotely run commands on client machines.

## Other Aevora services

The metadata, app, ISO, and update endpoints in `services/aevora-server/` are
not a complete authenticated Pi server deployment yet. The local gateway is
read-only and proxies to the configured Pi; do not expose the development
service ports directly. Search, configuration, file-manager, and package
manager services should remain localhost-bound unless their authentication,
firewall rules, systemd units, and data permissions have been reviewed on the
actual Pi.

Hardware permissions, GPIO integration, Bluetooth/audio devices, and
boot-time service ordering still require real-device testing.