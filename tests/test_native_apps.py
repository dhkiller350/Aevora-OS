"""Unit tests for the GTK-free logic of the native Aevora applications."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "native"))

from aevora_native import catalog, system  # noqa: E402


class SystemTests(unittest.TestCase):
    def test_os_release_parsing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "os-release"
            path.write_text('NAME="Aevora OS"\nID=aevora\n# comment\nVERSION="1.0 (Trixie)"\n',
                            encoding="utf-8")
            values = system.read_os_release(path)
        self.assertEqual(values["NAME"], "Aevora OS")
        self.assertEqual(values["ID"], "aevora")
        self.assertEqual(values["VERSION"], "1.0 (Trixie)")
        self.assertEqual(system.read_os_release("/nonexistent/os-release"), {})

    def test_branding_hook_os_release_identifies_aevora_on_debian(self):
        hook = (PROJECT_ROOT / "iso/config/hooks/live/9400-aevora-branding.hook.chroot").read_text()
        body = hook.split("cat > /usr/lib/os-release <<'EOF'\n", 1)[1].split("\nEOF\n", 1)[0]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "os-release"
            path.write_text(body + "\n", encoding="utf-8")
            values = system.read_os_release(path)
        self.assertEqual(values["NAME"], "Aevora OS")
        self.assertEqual(values["VERSION_ID"], "1.0")
        self.assertEqual(values["ID_LIKE"], "debian")
        self.assertEqual(values["VERSION_CODENAME"], "trixie")

    def test_live_session_detection(self):
        self.assertTrue(system.is_live_session(["boot=live", "quiet"], "/nonexistent"))
        self.assertFalse(system.is_live_session(["root=/dev/sda1"], "/nonexistent"))

    def test_hardware_summary_from_fake_proc_and_sys(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            proc = root / "proc"
            proc.mkdir()
            (proc / "cpuinfo").write_text(
                "processor\t: 0\nmodel name\t: Test CPU\n\nprocessor\t: 1\nmodel name\t: Test CPU\n")
            (proc / "meminfo").write_text("MemTotal:        4194304 kB\n")
            sysfs = root / "sys"
            disk = sysfs / "block" / "vda"
            disk.mkdir(parents=True)
            (disk / "size").write_text(str(25 * 1024 * 1024 * 2))
            (disk / "removable").write_text("0")
            loop = sysfs / "block" / "loop0"
            loop.mkdir()
            (loop / "size").write_text("100")
            net = sysfs / "class" / "net" / "enp1s0"
            net.mkdir(parents=True)
            (net / "operstate").write_text("up")
            (sysfs / "firmware" / "efi").mkdir(parents=True)
            facts = {fact.label: fact.value for fact in system.hardware_summary(proc, sysfs)}
        self.assertEqual(facts["Processor"], "Test CPU (2 logical CPUs)")
        self.assertEqual(facts["Memory"], "4.0 GB")
        self.assertEqual(facts["Firmware"], "UEFI")
        self.assertEqual(facts["Storage"], "vda: 25.0 GB")
        self.assertEqual(facts["Network"], "enp1s0 (wired/virtual, up)")
        self.assertEqual(facts["Graphics"], "None detected")


class CatalogTests(unittest.TestCase):
    def _write(self, document: object) -> Path:
        directory = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(directory))
        path = Path(directory) / "catalog.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    def test_project_catalog_loads_only_debian_amd64_packages(self):
        entries = catalog.load_catalog(PROJECT_ROOT / "apps/packages/catalog.json")
        self.assertTrue(entries)
        packages = {entry.package for entry in entries}
        self.assertIn("firefox-esr", packages)
        self.assertTrue(all(entry.source == "debian" for entry in entries))

    def test_invalid_package_name_is_rejected(self):
        path = self._write({"packages": [{"type": "apt", "aptPackage": "vlc; rm -rf /",
                                          "architecture": ["amd64"]}]})
        with self.assertRaises(catalog.CatalogError):
            catalog.load_catalog(path)

    def test_missing_and_malformed_catalog_errors(self):
        with self.assertRaises(catalog.CatalogError):
            catalog.load_catalog("/nonexistent/catalog.json")
        with self.assertRaises(catalog.CatalogError):
            catalog.load_catalog(self._write({"schemaVersion": 1}))

    def test_non_debian_entries_are_not_installable(self):
        path = self._write({"packages": [
            {"type": "apt", "aptPackage": "aevora-extra", "source": "aevora",
             "installable": True, "architecture": ["amd64"]},
            {"type": "apt", "aptPackage": "vlc", "source": "debian", "installable": True,
             "removable": True, "architecture": ["amd64"], "name": "VLC"},
        ]})
        entries = {entry.package: entry for entry in catalog.load_catalog(path)}
        with self.assertRaises(catalog.CatalogError):
            catalog.install_command(entries["aevora-extra"])
        command = catalog.install_command(entries["vlc"])
        self.assertEqual(command[:2], ["pkexec", "/bin/sh"])
        # The package is a positional argument, never part of the shell text.
        self.assertEqual(command[-1], "vlc")
        self.assertNotIn("vlc", command[3])
        self.assertEqual(catalog.remove_command(entries["vlc"])[-1], "vlc")

    def test_install_status_uses_dpkg_query(self):
        def runner(command):
            self.assertEqual(command[:2], ["dpkg-query", "-W"])
            return subprocess.CompletedProcess(command, 0, "install ok installed", "")
        self.assertTrue(catalog.is_installed("vlc", runner))

    def test_cancelled_authorization_message(self):
        result = subprocess.CompletedProcess([], 126, "", "")
        self.assertIn("cancelled", catalog.describe_failure(result))


if __name__ == "__main__":
    unittest.main()
