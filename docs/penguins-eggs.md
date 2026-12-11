# Experimental Penguins eggs route (separate from live-build)

> The supported way to build Aevora OS 1.0 is `scripts/build-iso.sh` with
> Debian live-build (see `docs/building.md`). This page is kept only as an
> alternative experiment.

This route remasters an **already installed**, disposable Debian Trixie amd64
XFCE machine. It does not use `scripts/build-iso.sh`, the live-build
`iso/config/` hooks, the Aevora package manager, or the Aevora Calamares
launcher. No eggs ISO has been built or boot-tested by this repository.
Do not use a personal workstation: a remaster can capture machine identity,
credentials, private files, repository keys, or history. Audit the resulting
image and eggs exclusions before sharing it. Do **not** use clone mode.

Official upstream references (current C/Go **penguins-eggs**, not the legacy
TypeScript project):

- [Quick start](https://github.com/pieroproietti/penguins-eggs/blob/master/DOCS/2-user-manual/1-quickstart.md)
- [Command reference](https://github.com/pieroproietti/penguins-eggs/blob/master/DOCS/2-user-manual/2-commands.md)
- [Releases](https://github.com/pieroproietti/penguins-eggs/releases)

On the dedicated installed host, install Debian's desktop prerequisites:

```bash
sudo apt-get install xfce4 lightdm firefox-esr python3
```

Install penguins-eggs from
the official project releases **after** verifying the release and package
provenance for your host; upstream also documents a source build requiring
GCC, make, Git and Go 1.25+. No third-party repository or remote shell script
is installed by this repository. Confirm that `eggs --help` and
`eggs remaster --help` on the installed version match the upstream reference.
The upstream quick start describes `sudo eggs tools repo add` for its own
repository/dependencies, but this command modifies APT trust and must be
reviewed separately before use.

From a trusted copy of this checkout on that host:

```bash
scripts/stage-eggs-desktop.sh --check
sudo scripts/stage-eggs-desktop.sh --apply
systemctl status aevora-eggs-preview.service
curl -f http://127.0.0.1:4173/apps/desktop/index.html
```

The explicit apply step copies the existing `apps/` and `branding/` assets to
`/opt/aevora`, installs the Home and Lock artwork under
`/usr/share/backgrounds/aevora/`, starts a localhost-only static server on
port 4173, and installs an XFCE autostart browser entry. It does not overwrite
an existing `/opt/aevora`, wallpaper directory, service, or autostart entry.
It does not configure XFCE wallpaper for existing profiles (select the
installed Home artwork manually in XFCE). It does not create an `aevora`
account or change LightDM autologin. Log into XFCE as a normal host user and
verify the browser page and desktop launcher **before** remastering.

Only after separately reviewing upstream package installation, exclusions,
system contents and free space, the upstream documented standard workflow is:

```bash
sudo eggs remaster
ls /home/eggs/*.iso
```

The upstream quick start describes a hybrid BIOS/UEFI ISO and an output under
`/home/eggs`, but this has **not** been validated for Aevora. Boot the image
in an isolated VM and check graphical login, browser autostart and service
availability before writing USB media. `eggs sysinstall calamares` and
`eggs sysinstall krill` are upstream installer routes, **not** an integrated
Aevora installer. Do not install onto a disk until that route has been
independently verified in a disposable VM. No automatic installer or
post-install migration is provided here.

The staged desktop is a static prototype: Search, Settings, Files, App Center,
the native installer API, and other localhost services are **not** started by
this route. Their unavailable states are expected, not evidence of a complete
OS. The existing live-build LightDM autologin is specific to its locked live
account and must not be copied to an installed machine. Likewise the
live-build `aevora-prototype.service` requires the live-only `aevora` user and
would fail on an ordinary installed Debian host. This route uses its own
dynamic-user server instead. An eggs-generated live user's credentials,
installer behavior and persistence to installed systems remain unverified.