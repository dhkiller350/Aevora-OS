# Aevora Release Hub updates

The full Aevora image uses the signed Release Hub repository:

- APT channel: `stable`
- Debian suite: `trixie`
- Repository: `https://aevora-release-hub.replit.app/api/apt/stable/`
- Update-list API: `https://aevora-release-hub.replit.app/api/updates/latest`

The public repository signing key is pinned in
`iso/config/includes.chroot/usr/share/keyrings/aevora-archive-keyring.gpg`.
Its fingerprint is
`B4310D3D3B0707E18D77A16757705B1107FCDACD`. The key was checked against the
hub's signed Trixie `InRelease` file before it was added. A key change requires
reviewing and updating this pin before clients trust the new repository key.

The Aevora source is included in the `full` image only when the keyring is
present. The `minimal` profile continues to use Debian repositories only.

## Publish a package

Sign in to the Release Hub at <https://aevora-release-hub.replit.app/> with an
authorized administrator account and publish a Debian package to the intended
channel and suite. The hub requires administrator authentication; this project
does not contain credentials and does not call a private publishing API.

The public `stable`/`trixie` package index currently contains no packages, and
the public latest-update endpoint returns an empty list. Clients will not find
Aevora updates until an administrator publishes packages through the hub.

APT package versions come from each package's Debian `Version` field, not a
human release label. Build an Aevora update-center package from the checked-in
source with:

```bash
scripts/build-aevora-update-center.sh
```

The package is written to
`generated-artifacts/aevora-update-center_1.0.1_all.deb`. The uploaded
1.0.0 package is not installed by the ISO; the hardened 1.0.1 package remains
a separate artifact until it has been reviewed and published.

## Install and configure the update center

The update-center package does not install or downgrade packages automatically.
It checks the Release Hub every six hours and can show desktop notifications.
Install a selected Aevora package with the command shown by the notification.

On a system with the pinned keyring:

```bash
sudo apt update
sudo apt install ./generated-artifacts/aevora-update-center_1.0.1_all.deb
sudo aevora-update-center configure stable trixie
sudo aevora-update-center check
```

`configure` verifies the keyring fingerprint, writes the APT source and
root-owned update settings atomically, then enables the systemd timer. It never
downloads a keyring from the server. On a system that did not come from an
Aevora image, obtain the keyring through a separately trusted channel before
installing or configuring the package.

The install command accepts only `aevora-*` package names, uses the pinned APT
keyring, and does not pass `--allow-downgrades`. The periodic checker validates
the root-owned configuration and update-list response, but treats that API as
notification data only. APT's signed package metadata remains the authority
for package contents and versions.

The systemd check service has a restricted filesystem view, explicit writable
APT cache paths, limited network families, a timeout, and privilege-escalation
protections. It checks for updates but never installs them by itself.

## Build a full image

The default full profile uses the Release Hub URI, Trixie suite and pinned
keyring. Override all three values only when deliberately selecting another
repository:

```bash
sudo env \
  AEVORA_PROFILE=full \
  AEVORA_REPOSITORY_URI='https://aevora-release-hub.replit.app/api/apt/stable/' \
  AEVORA_REPOSITORY_SUITE=trixie \
  AEVORA_REPOSITORY_KEYRING=/usr/share/keyrings/aevora-archive-keyring.gpg \
  scripts/build-iso.sh
```

`scripts/publishing-updates.md` documents the optional self-hosted Pi
repository. Its signing key uses a separate `aevora-pi-archive-keyring.gpg`
file, so it cannot silently replace the Release Hub trust key.

The project already configures GRUB for both Legacy BIOS and UEFI. This work
does not change motherboard firmware or Raspberry Pi EEPROM firmware.
