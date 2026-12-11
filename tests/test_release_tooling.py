"""Host preflight and ISO structure verification without a real ISO build."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_build_iso import BuildIsoPreflightTests

PROJECT_ROOT = Path(__file__).parents[1]
PREFLIGHT = PROJECT_ROOT / "scripts" / "preflight.sh"
VERIFY = PROJECT_ROOT / "scripts" / "verify-iso.sh"


class HostPreflightTests(unittest.TestCase):
    def _run(self, state: Path, os_release: str,
             drop_package: str | None = None,
             extra_env: dict[str, str] | None = None,
             mode: str = "--host") -> subprocess.CompletedProcess:
        fake_bin = state / "bin"
        fake_bin.mkdir()
        BuildIsoPreflightTests._write_host_shims(fake_bin)
        BuildIsoPreflightTests._write_command_shim(fake_bin / "id", body='printf "0\\n"')
        environment = os.environ.copy()
        environment.update(BuildIsoPreflightTests._host_environment(state))
        (state / "os-release").write_text(os_release, encoding="utf-8")
        if drop_package:
            index = Path(environment["FAKE_PACKAGE_INDEX"])
            text = subprocess.run(["xz", "-dc", str(index)], capture_output=True,
                                  text=True, check=True).stdout
            text = text.replace(f"Package: {drop_package}\n", "")
            index.write_bytes(subprocess.run(["xz", "-c"], input=text.encode(),
                                             capture_output=True, check=True).stdout)
        environment.update(extra_env or {})
        environment["PATH"] = f"{fake_bin}{os.pathsep}{environment['PATH']}"
        return subprocess.run([str(PREFLIGHT), mode], env=environment,
                              capture_output=True, text=True, check=False)

    def test_unsupported_host_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self._run(Path(directory), "ID=ubuntu\nVERSION_CODENAME=noble\n")
        self.assertEqual(result.returncode, 1)
        self.assertIn("unsupported build host 'ubuntu noble'", result.stderr)

    def test_package_missing_from_trixie_index_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self._run(Path(directory), "ID=debian\nVERSION_CODENAME=trixie\n",
                               drop_package="calamares")
        self.assertEqual(result.returncode, 1)
        self.assertIn("packages not found in Debian Trixie amd64: calamares", result.stderr)

    def test_insufficient_disk_space_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self._run(Path(directory), "ID=debian\nVERSION_CODENAME=trixie\n",
                               extra_env={"AEVORA_MIN_FREE_GB": "999999"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("the build needs at least 999999 GB", result.stderr)

    def test_insufficient_inode_headroom_stops_before_repository_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self._run(
                Path(directory),
                "ID=debian\nVERSION_CODENAME=trixie\n",
                extra_env={"AEVORA_MIN_FREE_INODES": "1000000"},
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn("only 999999 free inodes", result.stderr)
        self.assertNotIn("Debian mirror", result.stdout + result.stderr)

    def test_mount_failure_stops_before_dependency_or_network_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self._run(
                Path(directory),
                "ID=debian\nVERSION_CODENAME=trixie\n",
                extra_env={"FAKE_MOUNT_FAIL": "1"},
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn("live-build cannot mount its chroot filesystems", result.stderr)
        self.assertNotIn("Build dependency and repository checks", result.stdout)

    def test_interrupted_dpkg_transaction_stops_before_dependency_installation(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self._run(
                Path(directory),
                "ID=debian\nVERSION_CODENAME=trixie\n",
                extra_env={"FAKE_DPKG_AUDIT": "1"},
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn("interrupted or incomplete package installation", result.stderr)
        self.assertNotIn("Build dependency and repository checks", result.stdout)

    def test_passing_host(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self._run(Path(directory), "ID=debian\nVERSION_CODENAME=trixie\n")
        self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        self.assertIn("every image package exists", result.stdout)
        self.assertIn("NOTE: override in effect: AEVORA_MIN_FREE_GB (value is not printed).", result.stdout)


class VerifyIsoStructureTests(unittest.TestCase):
    def _verify(self, el_torito: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            fake_bin = state / "bin"
            fake_bin.mkdir()
            iso = state / "test.iso"
            iso.write_text("controlled test image\n", encoding="utf-8")
            menu = PROJECT_ROOT / "iso/config/bootloaders/grub-efi/grub.cfg"
            BuildIsoPreflightTests._write_command_shim(
                fake_bin / "xorriso",
                body=(
                    'case "$3" in\n'
                    '  -find) printf "%s\\n" /live/vmlinuz /live/initrd.img '
                    '/live/filesystem.squashfs /EFI/boot/bootx64.efi /boot/grub/grub.cfg ;;\n'
                    f'  -report_el_torito) printf "{el_torito}" ;;\n'
                    f'  -osirrox) cp "{menu}" "$7" ;;\n'
                    "esac"
                ),
            )
            environment = os.environ.copy()
            environment["PATH"] = f"{fake_bin}{os.pathsep}{environment['PATH']}"
            return subprocess.run([str(VERIFY), "--structure", str(iso)], env=environment,
                                  capture_output=True, text=True, check=False)

    def test_bios_and_uefi_image_passes(self):
        result = self._verify(
            "El Torito boot img :   1  BIOS  y\\nEl Torito boot img :   2  UEFI  y\\n"
        )
        self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        self.assertIn("Try, Install, Hardware Test and Advanced Options", result.stdout)

    def test_bios_only_image_is_refused(self):
        result = self._verify("El Torito boot img :   1  BIOS  y\\n")
        self.assertEqual(result.returncode, 1)
        self.assertIn("no UEFI boot image", result.stderr)


if __name__ == "__main__":
    unittest.main()
