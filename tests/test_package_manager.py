"""Security and behavior coverage for App Center and repository trust."""

from __future__ import annotations

import importlib.util
import json
import os
import runpy
import stat
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock


PROJECT_ROOT = Path(__file__).parents[1]
SERVICE_PATH = PROJECT_ROOT / "services" / "package-manager" / "installer.py"
HELPER_PATH = PROJECT_ROOT / "iso/config/includes.chroot/usr/local/libexec/aevora-package-helper"
SPEC = importlib.util.spec_from_file_location("aevora_package_manager", SERVICE_PATH)
assert SPEC and SPEC.loader
package_manager = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(package_manager)


class PackageManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = json.loads(
            (PROJECT_ROOT / "apps" / "packages" / "catalog.json").read_text(encoding="utf-8")
        )["packages"]

    def test_catalog_contains_only_approved_real_debian_packages(self):
        expected = {
            "firefox-esr", "vlc", "gimp", "libreoffice",
            "git", "python3", "thunar", "mousepad",
        }
        self.assertEqual({package["id"] for package in self.catalog}, expected)
        for package in self.catalog:
            with self.subTest(package=package["id"]):
                self.assertEqual(package["source"], "debian")
                self.assertEqual(package["type"], "apt")
                self.assertEqual(package["packageUrl"], f"apt://{package['aptPackage']}")
                package_manager.validate_manifest(package, "amd64")

    def test_unknown_and_argument_like_ids_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown package"):
            package_manager.package_manifest("not-approved", "amd64")
        for unsafe in ("vlc --purge", "vlc;id", "../vlc", ""):
            with self.subTest(package_id=unsafe):
                with self.assertRaisesRegex(ValueError, "invalid|invalid".capitalize()):
                    package_manager.validate_package_id(unsafe)

    def test_development_mode_never_attempts_install(self):
        with mock.patch.dict(os.environ, {"AEVORA_PACKAGE_MODE": "development"}, clear=False):
            with mock.patch.object(package_manager, "native_operation") as native:
                with self.assertRaisesRegex(RuntimeError, "Development Mode"):
                    package_manager.install_package("vlc")
                native.assert_not_called()

    def test_approved_install_uses_exact_policykit_helper_arguments(self):
        manifest = package_manager.package_manifest("vlc")
        completed = subprocess.CompletedProcess([], 0, "", "")
        with (
            mock.patch.dict(os.environ, {"AEVORA_PACKAGE_MODE": "native"}, clear=False),
            mock.patch.object(Path, "is_file", return_value=True),
            mock.patch.object(package_manager.subprocess, "run", return_value=completed) as run,
            mock.patch.object(package_manager, "package_state", return_value={"state": "Installed"}),
        ):
            result = package_manager.native_operation("install", manifest)
        self.assertEqual(result["state"], "Installed")
        self.assertEqual(
            run.call_args.args[0],
            [package_manager.PKEXEC, package_manager.PACKAGE_HELPER, "install", "vlc"],
        )
        self.assertNotIn("timeout", run.call_args.kwargs)

    def test_approved_remove_and_update_use_only_catalog_id(self):
        manifest = package_manager.package_manifest("gimp")
        completed = subprocess.CompletedProcess([], 0, "", "")
        with (
            mock.patch.object(Path, "is_file", return_value=True),
            mock.patch.object(package_manager.subprocess, "run", return_value=completed) as run,
            mock.patch.object(package_manager, "package_state", return_value={"state": "Installed"}),
        ):
            package_manager.native_operation("remove", manifest)
            package_manager.native_operation("update", manifest)
        self.assertEqual(run.call_args_list[0].args[0][-2:], ["remove", "gimp"])
        self.assertEqual(run.call_args_list[1].args[0][-2:], ["update", "gimp"])

    def test_required_system_package_cannot_be_removed(self):
        manifest = package_manager.package_manifest("python3")
        with (
            mock.patch.object(Path, "is_file", return_value=True),
            self.assertRaisesRegex(RuntimeError, "cannot be removed"),
        ):
            package_manager.native_operation("remove", manifest)

    def test_package_state_detects_available_upgrade(self):
        installed = subprocess.CompletedProcess([], 0, "ii \t1.0-1", "")
        policy = subprocess.CompletedProcess([], 0, "Installed: 1.0-1\nCandidate: 2.0-1\n", "")
        with (
            mock.patch.dict(os.environ, {"AEVORA_PACKAGE_MODE": "native"}, clear=False),
            mock.patch.object(package_manager.subprocess, "run", side_effect=[installed, policy]),
        ):
            state = package_manager.package_state(package_manager.package_manifest("gimp"))
        self.assertEqual(state["state"], "Update Available")
        self.assertTrue(state["installed"])
        self.assertTrue(state["updateAvailable"])

    def test_signed_source_uses_release_hub_trixie_suite_and_dedicated_keyring(self):
        source = (
            PROJECT_ROOT
            / "iso/config/includes.chroot/etc/apt/sources.list.d/aevora.sources"
        ).read_text(encoding="utf-8")
        self.assertIn("URIs: https://aevora-release-hub.replit.app/api/apt/stable/", source)
        self.assertIn("Suites: trixie", source)
        self.assertIn("Signed-By: /usr/share/keyrings/aevora-archive-keyring.gpg", source)
        self.assertNotIn("trusted=yes", source)

    def test_missing_aevora_key_does_not_block_debian_catalog_packages(self):
        helper = HELPER_PATH.read_text(encoding="utf-8")
        self.assertIn('manifest["source"] == "aevora" and not KEYRING.is_file()', helper)
        self.assertNotIn("if not KEYRING.is_file():", helper)

    def test_native_unit_uses_dedicated_noninteractive_polkit_subject(self):
        base = PROJECT_ROOT / "iso/config/includes.chroot/etc"
        unit = (base / "systemd/system/aevora-package-manager.service").read_text(encoding="utf-8")
        rule = (base / "polkit-1/rules.d/50-aevora-packages.rules").read_text(encoding="utf-8")
        setup = (PROJECT_ROOT / "iso/config/hooks/live/9500-aevora-setup.hook.chroot").read_text(encoding="utf-8")
        self.assertIn("User=aevora-packages", unit)
        self.assertIn("NoNewPrivileges=false", unit)
        self.assertNotIn("ProtectSystem=", unit)
        self.assertNotIn("ReadWritePaths=/opt/aevora/apps", unit)
        self.assertIn('subject.user === "aevora-packages"', rule)
        self.assertIn('action.lookup("program") === "/usr/local/libexec/aevora-package-helper"', rule)
        self.assertNotIn("subject.active", rule)
        self.assertIn("--shell /usr/sbin/nologin", setup)
        self.assertIn("chown root:root /opt/aevora/apps /opt/aevora/apps/packages /opt/aevora/apps/packages/catalog.json", setup)

    def run_helper(self, operation="install", package_id="vlc", catalog=None,
                   catalog_mode=stat.S_IFREG | 0o644, writable_parent=False):
        manifest = self.catalog[1] if catalog is None else catalog
        payload = json.dumps({"packages": [manifest]})

        def metadata(path):
            mode = catalog_mode if str(path) == "/opt/aevora/apps/packages/catalog.json" else stat.S_IFDIR | 0o755
            if writable_parent and str(path) == "/opt/aevora/apps/packages":
                mode = stat.S_IFDIR | 0o777
            return os.stat_result((mode, 0, 0, 1, 0, 0, 0, 0, 0, 0))

        with (
            mock.patch.object(sys, "argv", [str(HELPER_PATH), operation, package_id]),
            mock.patch("os.geteuid", return_value=0),
            mock.patch.object(Path, "lstat", autospec=True, side_effect=metadata),
            mock.patch.object(Path, "read_text", return_value=payload),
            mock.patch.object(Path, "is_file", return_value=False),
            mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run,
        ):
            with self.assertRaises(SystemExit) as exit_result:
                runpy.run_path(str(HELPER_PATH), run_name="__main__")
        return exit_result.exception, run

    def test_helper_rejects_writable_catalog_before_apt(self):
        for settings in (
            {"catalog_mode": stat.S_IFREG | 0o666},
            {"catalog_mode": stat.S_IFLNK | 0o777},
            {"writable_parent": True},
        ):
            with self.subTest(settings=settings):
                exit_result, run = self.run_helper(**settings)
                self.assertIn("root-owned", str(exit_result))
                run.assert_not_called()

    def test_helper_offline_debian_install_does_not_refresh_indexes(self):
        exit_result, run = self.run_helper()
        self.assertEqual(exit_result.code, 0)
        args = run.call_args.args[0]
        self.assertEqual(args[0], "/usr/bin/apt-get")
        self.assertIn("Acquire::Retries=0", args)
        self.assertIn("Acquire::http::Timeout=15", args)
        self.assertEqual(args[-4:], ["install", "--no-install-recommends", "--assume-yes", "vlc"])
        self.assertNotIn("update", args)
        self.assertEqual(run.call_args.kwargs["env"]["DEBIAN_FRONTEND"], "noninteractive")

    def test_helper_rejects_unapproved_operations_and_removal(self):
        for operation, package_id in (("purge", "vlc"), ("remove", "python3"), ("install", "unknown")):
            with self.subTest(operation=operation, package_id=package_id):
                exit_result, run = self.run_helper(operation, package_id, catalog=self.catalog[5])
                self.assertNotEqual(exit_result.code, 0)
                run.assert_not_called()

    def test_helper_update_and_remove_use_narrow_apt_commands(self):
        for operation, expected in (
            ("update", ["install", "--no-install-recommends", "--assume-yes", "--only-upgrade", "vlc"]),
            ("remove", ["remove", "--assume-yes", "vlc"]),
        ):
            with self.subTest(operation=operation):
                exit_result, run = self.run_helper(operation)
                self.assertEqual(exit_result.code, 0)
                self.assertEqual(run.call_args.args[0][-len(expected):], expected)

    def test_project_contains_no_private_signing_key_files(self):
        forbidden = {"secring.gpg", "private.key", "private.gpg", "secret.key", "secret.gpg"}
        roots = [PROJECT_ROOT / "repo", PROJECT_ROOT / "iso/config/includes.chroot/usr/share/keyrings"]
        discovered = []
        for root in roots:
            if root.exists():
                discovered.extend(path for path in root.rglob("*") if path.is_file())
        self.assertFalse([path for path in discovered if path.name.lower() in forbidden])
        setup = (PROJECT_ROOT / "scripts/setup-aevora-repo-key.sh").read_text(encoding="utf-8")
        self.assertIn("/srv/aevora/gnupg", setup)
        self.assertIn("--export", setup)
        self.assertNotIn("--export-secret", setup)

    def test_repository_script_generates_standard_signed_metadata(self):
        updater = (PROJECT_ROOT / "scripts/update-aevora-repo.sh").read_text(encoding="utf-8")
        for required in (
            "pool/main",
            "dists/$SUITE/$COMPONENT/binary-$ARCHITECTURE/Packages",
            "dpkg-scanpackages",
            'gzip -n -9 -c "$packages_path" >"$packages_path.gz"',
            "apt-ftparchive",
            "Release.gpg",
            "InRelease",
        ):
            self.assertIn(required, updater)
        self.assertNotIn("--export-secret", updater)

    def test_offline_copy_preserves_debian_repository_availability(self):
        frontend = (PROJECT_ROOT / "apps/packages/index.html").read_text(encoding="utf-8")
        self.assertIn("Aevora Repository Offline", frontend)
        self.assertIn("Debian Official applications remain available", frontend)


if __name__ == "__main__":
    unittest.main()