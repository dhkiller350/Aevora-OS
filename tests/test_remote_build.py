"""Remote ISO workflow, release-version staging, and recovery safety."""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).parents[1]


class RemoteBuildTests(unittest.TestCase):
    def test_custom_product_version_updates_only_staged_image_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            staged_config = root / "config"
            shutil.copytree(PROJECT_ROOT / "iso/config", staged_config)
            metadata = root / "version.json"
            shutil.copy2(PROJECT_ROOT / "version.json", metadata)
            result = subprocess.run(
                [
                    "python3",
                    str(PROJECT_ROOT / "scripts/set-image-version.py"),
                    str(staged_config),
                    "1.0",
                    "9.0.0.1",
                    str(metadata),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
            hook = (staged_config / "hooks/live/9400-aevora-branding.hook.chroot").read_text()
            release = (staged_config / "includes.binary/aevora-release.txt").read_text()
            branding = (
                staged_config
                / "includes.chroot/usr/share/calamares/branding/aevora/branding.desc"
            ).read_text()
            self.assertIn('VERSION_ID="9.0.0.1"', hook)
            self.assertIn('PRETTY_NAME="Aevora OS 9.0.0.1"', hook)
            self.assertIn("Aevora OS 9.0.0.1", release)
            self.assertIn('versionedName:       "Aevora OS 9.0.0.1"', branding)
            self.assertEqual(json.loads(metadata.read_text())["version"], "9.0.0.1")
            self.assertEqual(json.loads((PROJECT_ROOT / "version.json").read_text())["version"], "1.0")
            self.assertIn('VERSION_ID="1.0"', (PROJECT_ROOT / "iso/config/hooks/live/9400-aevora-branding.hook.chroot").read_text())

    def test_invalid_custom_version_is_rejected_before_writing_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            staged_config = root / "config"
            shutil.copytree(PROJECT_ROOT / "iso/config", staged_config)
            metadata = root / "version.json"
            shutil.copy2(PROJECT_ROOT / "version.json", metadata)
            before = metadata.read_bytes()
            result = subprocess.run(
                [
                    "python3",
                    str(PROJECT_ROOT / "scripts/set-image-version.py"),
                    str(staged_config),
                    "1.0",
                    "../../etc",
                    str(metadata),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(metadata.read_bytes(), before)

    def test_build_all_help_and_bad_profile_are_safe(self):
        help_result = subprocess.run(
            [str(PROJECT_ROOT / "scripts/build-all.sh"), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(help_result.returncode, 0, msg=help_result.stderr)
        self.assertIn("--profile minimal|full", help_result.stdout)
        invalid = subprocess.run(
            [str(PROJECT_ROOT / "scripts/build-all.sh"), "--profile", "windows"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(invalid.returncode, 2)
        self.assertIn("profile must be minimal or full", invalid.stderr)

    def test_workflow_is_manual_restricted_to_dedicated_main_runner(self):
        workflow = (PROJECT_ROOT / ".github/workflows/build-iso.yml").read_text()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertNotIn("pull_request:", workflow)
        self.assertIn("refs/heads/main", workflow)
        self.assertIn("vars.AEVORA_ISO_WORKER_ENABLED == 'true'", workflow)
        self.assertIn("self-hosted, linux, x64, aevora-iso-build", workflow)
        self.assertIn("environment: aevora-iso-build", workflow)
        self.assertIn("cancel-in-progress: false", workflow)
        self.assertIn("if: always()", workflow)
        self.assertIn("iso/dist/**", workflow)
        self.assertIn("iso/logs/**", workflow)
        self.assertIn("actions/checkout@11d5960a326750d5838078e36cf38b85af677262", workflow)
        self.assertIn("actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02", workflow)

    def test_diagnostics_do_not_dump_environment_values(self):
        environment = os.environ.copy()
        environment["AEVORA_TEST_PRIVATE_VALUE"] = "must-not-appear"
        result = subprocess.run(
            [str(PROJECT_ROOT / "scripts/diagnose-build.sh")],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertNotIn("must-not-appear", result.stdout + result.stderr)
        self.assertIn("No filesystem repair or cleanup was attempted", result.stdout)

    def test_build_refuses_a_second_process_without_removing_existing_iso(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scripts = root / "scripts"
            iso_dist = root / "iso/dist"
            scripts.mkdir()
            iso_dist.mkdir(parents=True)
            shutil.copy2(PROJECT_ROOT / "scripts/build-iso.sh", scripts / "build-iso.sh")
            shutil.copy2(PROJECT_ROOT / "version.json", root / "version.json")
            iso = iso_dist / "Aevora-OS-1.0-amd64.iso"
            iso.write_bytes(b"previous verified release")
            lock_path = root / "iso/.aevora-build.lock"
            with lock_path.open("w", encoding="utf-8") as lock_file:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                result = subprocess.run(
                    [str(scripts / "build-iso.sh")],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            self.assertEqual(result.returncode, 1)
            self.assertIn("another Aevora build or cleanup is active", result.stderr)
            self.assertEqual(iso.read_bytes(), b"previous verified release")

    def test_cleanup_keeps_unknown_files_and_never_uses_lazy_unmount(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scripts = root / "scripts"
            build = root / "iso/build"
            dist = root / "iso/dist"
            fake_bin = root / "fake-bin"
            scripts.mkdir()
            build.mkdir(parents=True)
            dist.mkdir(parents=True)
            fake_bin.mkdir()
            (scripts / "clean-build.sh").write_bytes(
                (PROJECT_ROOT / "scripts/clean-build.sh").read_bytes()
            )
            (scripts / "clean-build.sh").chmod(0o755)
            (build / "generated.marker").write_text("owned build output")
            (dist / "Aevora-OS-1.0-amd64.iso").write_bytes(b"generated iso")
            (dist / "keep-this-user-file.txt").write_text("do not remove")
            fake_id = fake_bin / "id"
            fake_id.write_text("#!/bin/sh\nprintf '0\\n'\n")
            fake_id.chmod(0o755)
            environment = os.environ.copy()
            environment["PATH"] = f"{fake_bin}{os.pathsep}{environment['PATH']}"
            result = subprocess.run(
                [str(scripts / "clean-build.sh"), "--all"],
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
            self.assertFalse(build.exists())
            self.assertFalse((dist / "Aevora-OS-1.0-amd64.iso").exists())
            self.assertTrue((dist / "keep-this-user-file.txt").is_file())
            self.assertNotIn("umount -l", (scripts / "clean-build.sh").read_text())


if __name__ == "__main__":
    unittest.main()
