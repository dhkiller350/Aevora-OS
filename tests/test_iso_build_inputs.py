"""Regression tests for offline installer packages and ZIP-build timestamps."""

from __future__ import annotations

import gzip
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).parents[1]
CONFLICT_CHECK = PROJECT_ROOT / "scripts" / "check-package-list-conflicts.py"
EPOCH_HELPER = PROJECT_ROOT / "scripts" / "resolve-source-date-epoch.sh"
PREFLIGHT_SCRIPT = PROJECT_ROOT / "scripts" / "preflight.sh"
GRUB_BIOS_LIST = PROJECT_ROOT / "iso/config/package-lists/installer-grub-bios.list.binary"
GRUB_UEFI_LIST = PROJECT_ROOT / "iso/config/package-lists/installer-grub-uefi.list.binary"
GRUB_UEFI_PACKAGES = {"grub-efi", "grub-efi-amd64", "grub-efi-amd64-signed"}


class OfflineGrubPackageTests(unittest.TestCase):
    def test_bios_and_uefi_packages_are_in_independent_binary_lists(self):
        bios = set(GRUB_BIOS_LIST.read_text(encoding="utf-8").split())
        uefi = set(GRUB_UEFI_LIST.read_text(encoding="utf-8").split())
        self.assertIn("grub-pc", bios)
        self.assertTrue(GRUB_UEFI_PACKAGES.issubset(uefi))
        self.assertFalse(bios & GRUB_UEFI_PACKAGES)
        self.assertEqual((bios & {"grub-pc"}), {"grub-pc"})

        result = subprocess.run(
            ["python3", str(CONFLICT_CHECK), "--root", str(PROJECT_ROOT)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        self.assertIn("No mutually exclusive", result.stdout)

    def test_conflicting_grub_packages_in_one_binary_list_are_rejected(self):
        with tempfile.TemporaryDirectory(prefix="aevora-package-conflict-") as directory:
            package_lists = Path(directory) / "iso/config/package-lists"
            package_lists.mkdir(parents=True)
            (package_lists / "installer.list.binary").write_text(
                "grub-pc\ngrub-efi-amd64\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                ["python3", str(CONFLICT_CHECK), "--root", directory],
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn("grub-pc conflicts with grub-efi-amd64", result.stderr)
        self.assertIn("separate binary package-list files", result.stderr)

    def test_preflight_refuses_conflicts_before_host_or_network_checks(self):
        with tempfile.TemporaryDirectory(prefix="aevora-preflight-conflict-") as directory:
            root = Path(directory)
            scripts = root / "scripts"
            package_lists = root / "iso/config/package-lists"
            scripts.mkdir()
            package_lists.mkdir(parents=True)
            shutil.copy2(PREFLIGHT_SCRIPT, scripts / "preflight.sh")
            shutil.copy2(CONFLICT_CHECK, scripts / "check-package-list-conflicts.py")
            (package_lists / "installer.list.binary").write_text(
                "grub-pc\ngrub-efi\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                ["/bin/bash", str(scripts / "preflight.sh"), "--source"],
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn("grub-pc conflicts with grub-efi", result.stderr)
        self.assertNotIn("Running Python syntax check", result.stdout)
        self.assertNotIn("cannot download", result.stderr)

    def test_conflicting_grub_packages_across_chroot_lists_are_rejected(self):
        with tempfile.TemporaryDirectory(prefix="aevora-chroot-conflict-") as directory:
            package_lists = Path(directory) / "iso/config/package-lists"
            package_lists.mkdir(parents=True)
            (package_lists / "bios.list.chroot").write_text("grub-pc\n", encoding="utf-8")
            (package_lists / "uefi.list.chroot").write_text(
                "grub-efi-amd64\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                ["python3", str(CONFLICT_CHECK), "--root", directory],
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn("bios.list.chroot, uefi.list.chroot", result.stderr)


class SourceDateEpochTests(unittest.TestCase):
    def _resolve(self, path: Path, value: str | None = None) -> subprocess.CompletedProcess[str]:
        environment = {"PATH": str(path)}
        if value is not None:
            environment["SOURCE_DATE_EPOCH"] = value
        return subprocess.run(
            ["/bin/bash", str(EPOCH_HELPER)],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_zip_without_git_history_uses_a_valid_deterministic_gzip_timestamp(self):
        with tempfile.TemporaryDirectory(prefix="aevora-no-git-path-") as directory:
            result = self._resolve(Path(directory))
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        epoch = int(result.stdout.strip())
        self.assertEqual(epoch, 946684800)
        compressed = gzip.compress(b"Aevora source archive", mtime=epoch)
        self.assertEqual(int.from_bytes(compressed[4:8], "little"), epoch)
        self.assertEqual(gzip.decompress(compressed), b"Aevora source archive")

    def test_git_commit_time_is_used_when_available(self):
        with tempfile.TemporaryDirectory(prefix="aevora-fake-git-") as directory:
            fake_git = Path(directory) / "git"
            fake_git.write_text("#!/bin/sh\nprintf '1234567890\\n'\n", encoding="utf-8")
            fake_git.chmod(0o755)
            result = self._resolve(Path(directory))
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(result.stdout.strip(), "1234567890")

    def test_invalid_or_unrepresentable_epoch_is_rejected(self):
        with tempfile.TemporaryDirectory(prefix="aevora-epoch-validation-") as directory:
            for value in ("not-a-date", "-1", "4294967296", "99999999999"):
                with self.subTest(value=value):
                    result = self._resolve(Path(directory), value)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("SOURCE_DATE_EPOCH", result.stderr)

    def test_maximum_gzip_timestamp_is_accepted(self):
        with tempfile.TemporaryDirectory(prefix="aevora-epoch-max-") as directory:
            result = self._resolve(Path(directory), "4294967295")
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(result.stdout.strip(), "4294967295")


if __name__ == "__main__":
    unittest.main()
