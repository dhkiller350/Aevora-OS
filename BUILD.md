# Aevora OS remote ISO builds

The repository includes a manual GitHub Actions workflow that builds an Aevora
OS ISO on a dedicated Debian 13 (Trixie) amd64 machine. It builds the selected
`minimal` or `full` profile, checks BIOS and UEFI ISO structure, verifies the
SHA-256 checksum, and uploads the ISO, checksum, build notes, logs, and any
failure diagnostics as a workflow artifact.

This is an ISO build worker, not an installed-system APT publisher. The `full`
image can use the configured Aevora Release Hub APT source, but this workflow
does not publish packages to that hub or update already-installed computers.
It also does not flash a motherboard BIOS; it keeps GRUB boot support for both
legacy PC BIOS and UEFI.

## Requirements before enabling the workflow

Provision a dedicated, isolated Debian 13 Trixie amd64 VM or VPS. Do not use a
Raspberry Pi, Windows, WSL, the Replit container, or a personal workstation.
The host must provide:

- At least 40 GB free on the filesystem containing the checkout's `iso/`
  directory.
- At least 50,000 free inodes; the preflight checks this before the build.
- Root-capable `mount`/`umount` operations for live-build chroot mounts.
- 4 or more CPU cores and 8 GiB or more RAM are recommended.
- An isolated runner account with reviewed, non-interactive `sudo` access, or
  an ephemeral VM that is discarded after a build.

Allocate enough disk for Debian, installed build packages, and 40 GB of free
build space. An 80 GB or larger system disk is a practical starting point.

## GitHub setup

1. In the `dhkiller350/Aevora-OS` repository settings, create a self-hosted
   Linux x64 runner on the dedicated Debian VM. Add the custom label
   `aevora-iso-build`.
2. Restrict the runner group to this repository only. Do not allow pull-request
   workflows or other repositories to use this machine. The workflow is manual
   dispatch only and runs only from `main`.
3. Create the GitHub Actions environment named `aevora-iso-build`. Require an
   owner/admin reviewer before jobs can enter that environment. Keep workflow
   permissions limited to read access.
4. In **Settings → Secrets and variables → Actions → Variables**, set
   `AEVORA_ISO_WORKER_ENABLED` to `true` only after the runner and required
   environment reviewer are configured. The build job is disabled until this
   variable is set.
5. Keep the runner isolated from personal files, production credentials, and
   other services. A workflow running on a self-hosted runner can execute code
   on that host. Rebuild or discard the VM if an unexpected workflow runs.

The repository is public. GitHub Actions logs and workflow artifacts may be
visible to anyone who can read the repository. Do not put secrets, private
mirror credentials, or private host data in workflow inputs or logs. Make the
repository private first if the ISO or logs must not be public.

## Start a build

1. Open **Actions → Aevora ISO worker → Run workflow** and select branch `main`.
2. Choose `minimal` or `full`, then enter a version such as `1.0` or
   `9.0.0.1`. The version is validated and applied to the staged OS identity,
   installer branding, release label, and artifact name without modifying the
   checked-in source version.
3. Wait for the environment reviewer to approve the run. GitHub displays the
   actual running job and step. The build does not report simulated progress.
4. Open the completed run and download the `aevora-os-…` artifact for the
   verified ISO, SHA-256 sums, and build information. The separate
   `aevora-os-logs-…` artifact contains saved logs and failure diagnostics.

Use **Cancel workflow** to stop a running build and **Re-run jobs** to retry
after fixing a failure. A retry builds from a clean `iso/build` directory when
no mounts remain. Artifacts are retained for 30 days, subject to the
repository's GitHub Actions retention limit.

The workflow does not create a public GitHub Release or publish an ISO to the
Release Hub. Download the verified artifact for review. Release Hub dashboard
controls and APT publication require the Release Hub application source and
separate approval work.

## Build directly on a Debian host

The same guarded pipeline can run from a checkout on the dedicated host:

```sh
sudo scripts/build-all.sh --profile minimal --version 1.0
```

Use `--profile full` or another numeric dotted version as needed. The script
checks the OS, architecture, free disk, free inodes, writable storage, mount
capability, and interrupted `dpkg` state before installing packages. It then
installs Debian build dependencies, runs the full source and host preflight,
builds the ISO, and verifies the resulting image and checksum.

For a host where dependencies are already installed:

```sh
sudo scripts/build-all.sh --profile full --version 1.0 --skip-dependencies
```

Outputs are written under `iso/dist/`; complete build logs are under
`iso/logs/`. Verify them again with:

```sh
scripts/verify-iso.sh iso/dist/Aevora-OS-1.0-amd64.iso
```

Replace `1.0` with the version used for that build.

To collect a read-only diagnostic report:

```sh
scripts/diagnose-build.sh
```

To remove only Aevora's generated build tree and recognized release files:

```sh
sudo scripts/clean-build.sh --all
```

This command keeps build logs and unknown files in `iso/dist/`. It will not
force-detach a busy mount.

## Verification limits

The workflow verifies that the image contains the expected BIOS and UEFI boot
structures and that its checksum matches. A successful build is not proof that
every physical PC boots or installs correctly. Run the BIOS/UEFI VM and
installation acceptance tests separately on a privileged Debian/KVM host. Do
not describe an ISO as boot-tested or installation-tested until those tests
actually pass.
