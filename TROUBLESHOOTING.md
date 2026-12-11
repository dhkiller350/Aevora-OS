# Aevora ISO worker troubleshooting

Start with the failed GitHub Actions step and the diagnostic artifact from that
run. The worker uploads real logs and diagnostics; it does not fabricate an ISO
or show simulated progress. On the Debian worker, you can also run:

```sh
scripts/diagnose-build.sh
```

The report reads operating-system, disk, inode, mount, package-manager, and
build-log metadata. It does not print environment variables or log contents,
and it does not repair or delete anything.

## The workflow stays queued

- Confirm the dedicated runner is online and has all labels:
  `self-hosted`, `linux`, `x64`, and `aevora-iso-build`.
- Confirm the repository runner group permits this repository.
- Confirm the run uses `main`; the workflow intentionally refuses other
  branches.
- Approve the `aevora-iso-build` environment if GitHub is waiting for review.

## Host, storage, or mount preflight fails

- Use a dedicated Debian 13 Trixie amd64 VM or VPS. Windows, WSL, containers
  without mount privileges, Raspberry Pi, and non-amd64 hosts are not supported
  build workers.
- Free at least 40 GB on the filesystem containing the checkout and at least
  50,000 inodes. The default checks can be deliberately changed with
  `AEVORA_MIN_FREE_GB` and `AEVORA_MIN_FREE_INODES`; do not lower them to hide a
  storage problem.
- A read-only filesystem, `Input/output error`, `Structure needs cleaning`, or
  `No space left on device` means the build must stop. Preserve the runner and
  `iso/build` evidence, inspect the VM/storage provider, and use their supported
  recovery procedure while the filesystem is unmounted.
- Do not force a damaged filesystem read-write. Do not run `fsck` against a
  mounted filesystem. Do not use lazy/forced unmounts. This project does not
  automatically run filesystem repair commands.
- If the temporary mount check cannot mount and normally unmount tmpfs, the
  runner lacks the privileges live-build needs. Use a dedicated VM with mount
  capability; do not try to bypass the check.

## Debian package installation or dpkg is incomplete

The preflight stops before installing build dependencies if `dpkg --audit`
reports an interrupted transaction. Review the Debian package manager output
and repair the host deliberately. The build scripts do not automatically run
`dpkg --configure -a` or choose how to resolve package conflicts.

If apt cannot fetch a package, check Debian Trixie network access, DNS, and
firewall rules. The worker uses official Debian Trixie repositories by default.
Do not put mirror credentials in workflow inputs or public logs.

## Build fails during live-build or chroot mounts

- Check `lb-config.log` and `lb-build.log` in the uploaded artifact.
- Confirm `mount` and `umount` work normally on the Debian host and that no
  container security policy blocks them.
- A failed or interrupted build retains `iso/build` for inspection. Do not
  delete it while any mount remains beneath that path.
- After confirming the host filesystem is healthy, run
  `sudo scripts/clean-build.sh` to remove the generated build tree. The script
  uses only normal unmount operations and refuses deletion if a mount remains.
- If a normal unmount reports “busy,” stop and inspect what still uses that
  mount. Do not replace it with `umount -l` or `umount -f`.

## Retrying and verifying

After correcting the host or source issue, use **Re-run jobs** in GitHub Actions.
The build serializes concurrent ISO builds and refuses to modify outputs if
another build or cleanup holds the lock. The next run starts from a clean build
tree after verifying no old mounts remain.

Download the artifact and check the checksum with:

```sh
sha256sum -c SHA256SUMS
```

The build verifies ISO structure, including BIOS and UEFI boot entries; it does
not boot the ISO. Use `scripts/test-iso.sh` on a privileged Debian/KVM machine
for boot and installation acceptance. A passing structural check is not a
physical-device or installation test.

## Missing dashboard or live APT publishing

This worker is the build backend only. It does not yet have Release Hub
dashboard controls, authenticated build history, release approval, or APT
publication. Those require the actual Release Hub application source. Do not
paste a GitHub token into the OS repository or into a build input to connect
the dashboard.
