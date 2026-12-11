# Optional: self-hosted Pi APT updates

The default full ISO uses the signed Aevora Release Hub. See
`release-hub.md` for that flow and the hardened update-center package.
This guide is only for operators who choose to serve their own repository from
a Raspberry Pi.

The supported update path is **signed Debian packages through APT**, not an
arbitrary ZIP copied onto an installed system. A ZIP is only the upload
container and must contain one or more trusted `.deb` packages. The package's
Debian `Version` field controls whether APT sees an upgrade; `--version` is a
release label for the Pi's retained release directory.

This flow builds and signs the repository on a trusted Debian publisher, then
uploads the signed repository to the Pi over SSH. The Pi serves read-only
files and never receives the signing private key. Installed computers check
for updates when APT refreshes; publishing does not force-install anything.

## 1. Prepare the signing machine

On the Debian 13 build/publisher machine:

```bash
sudo scripts/install-dependencies.sh --build
```

Create the repository signing key once. Keep its private key protected on this
trusted machine; do not copy it to the Pi or into source control.

```bash
AEVORA_GNUPG_HOME="$HOME/.local/share/aevora-repo-gnupg" \
AEVORA_PUBLIC_KEY_DIR="$HOME/.local/share/aevora-repo-keys" \
  scripts/setup-aevora-repo-key.sh
```

Copy **only** the exported public keyring into the image source:

```bash
install -D -m 0644 \
  "$HOME/.local/share/aevora-repo-keys/aevora-pi-archive-keyring.gpg" \
  iso/config/includes.chroot/usr/share/keyrings/aevora-pi-archive-keyring.gpg
```

The default `minimal` ISO profile deliberately omits the Aevora source. To
build an image with Aevora APT updates enabled, use the `full` profile and
include this public keyring.

## 2. Prepare the Pi

Use a supported Raspberry Pi OS/Debian installation; it can be 32-bit or
64-bit because the Pi only serves the repository files. The Pi 3B+ is suitable
for a small package repository, but not for amd64 ISO builds: its 1 GB RAM is
below the build script's recommendation and amd64 emulation is slow. Store the
repository on a USB SSD if possible.

If you use the example private-LAN URL, reserve `10.0.0.7` for the Pi in the
router. Create the `aevora` user first, then copy and run the read-only Nginx
setup script:

```bash
scp scripts/setup-aevora-repo-server.sh aevora@10.0.0.7:/tmp/
ssh aevora@10.0.0.7
sudo bash /tmp/setup-aevora-repo-server.sh
```

The script installs Nginx and rsync, creates `/srv/aevora/www/repo.releases`,
and serves the active `/repo/` symlink at `http://<pi-lan-address>:8080/repo/`.
The SSH account must be able to write to `/srv/aevora/www`. Nginx only serves
GET/HEAD requests. The publisher switches the symlink to a new versioned
release only after the upload completes; it retains older releases for
rollback.

The setup script refuses to take over an existing web root owned by someone
else, or to overwrite an existing Nginx configuration. Review those
conditions instead of forcing the install.

## 3. Configure installed systems

To opt into this local Pi repository in a new full image, build with:

```bash
sudo env \
  AEVORA_PROFILE=full \
  AEVORA_REPOSITORY_URI='http://10.0.0.7:8080/repo/' \
  AEVORA_REPOSITORY_SUITE=stable \
  AEVORA_REPOSITORY_KEYRING=/usr/share/keyrings/aevora-pi-archive-keyring.gpg \
  scripts/build-iso.sh
```

The build puts these values into the staged image only; it does not edit the
Hub-default source file. Private LAN/VPN URLs may use HTTP. Public hostnames
and IPs must use HTTPS; the URI helper rejects public HTTP. The Pi setup
script configures private HTTP only. Do not port-forward SSH or plain HTTP
8080. A VPN is preferred for remote SSH administration.

Already-installed systems need the matching
`aevora-pi-archive-keyring.gpg` at `/usr/share/keyrings/` and a Deb822 source
pointing to the Pi with `Suites: stable`. Without the matching keyring, APT
must reject the repository; do not disable signature checks.

## 4. Make and publish a release

Build Aevora `.deb` packages first. A package recipe exists for the update
center only; other Aevora components still need their own package recipes.
The ZIP must contain only `.deb` files and one version/architecture per
package name. Each package must have a valid Debian package name,
version, and `amd64` or `all` architecture. Increase the package's own
`Version` field for APT to recognize an update. The publisher carries forward
the previous package pool only after validating its signed `InRelease`,
`Packages.gz`, and every package hash. It rejects downgrades and refuses to
replace an existing package version with different bytes.

Create a ZIP, for example:

```bash
zip -j aevora-update-9.0.0.1.zip packages/*.deb
```

First connect once to the Pi and verify its SSH host key:

```bash
ssh aevora@10.0.0.7
```

Then publish. The script validates the ZIP contents, prints the package
metadata, asks you to confirm, builds a signed APT repository locally,
verifies its signature, and sends it using SSH/rsync:

```bash
AEVORA_GNUPG_HOME="$HOME/.local/share/aevora-repo-gnupg" \
scripts/publish-aevora-update.sh \
  --zip aevora-update-9.0.0.1.zip \
  --version 9.0.0.1 \
  --target aevora@10.0.0.7
```

Answer `y` at the confirmation prompt to publish. It uses strict SSH host-key
checking and requires key-based SSH access. For a remote Pi, use its Tailscale
name or another trusted VPN address for `--target`; do not expose SSH publicly.

To change the remote web path, set `AEVORA_PI_REPOSITORY_ROOT` to the absolute
path served as `/repo/` on the Pi. The remote deployment account needs write
access to that path's parent and its sibling `.releases` directory.

## 5. Install updates on Aevora

On an installed Aevora machine with the Aevora source and public key configured:

```bash
sudo apt update
apt-cache policy aevora-package-name
sudo apt install aevora-package-name
```

For packages that are already installed, use **Software Updates** or:

```bash
sudo apt full-upgrade
```

APT installs a newer package version only after verifying the repository
signature against the keyring. Debian's own security and package repositories
remain separate and enabled.

## Network choices

- **Same LAN:** use a router-reserved private IP such as `10.0.0.7`.
- **Remote administration:** connect to the Pi over a VPN, then SSH to its
  VPN hostname/address. Do not expose port 22.
- **Public update downloads:** use a domain and HTTPS reverse proxy. A public
  IP may change or sit behind CGNAT; public clients should not use a raw
  private IP or plain HTTP URL.
