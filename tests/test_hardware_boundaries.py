"""Focused tests for native installer and hardware safety boundaries."""

from __future__ import annotations

import unittest
import importlib.util
from pathlib import Path

from services.common.storage import disk_inventory, installable_devices
from services.network.network_service import validate_ssid
from services.bluetooth.bluetooth_service import address


TELEMETRY_PATH = Path(__file__).parents[1] / "services" / "system-telemetry" / "telemetry.py"
telemetry_spec = importlib.util.spec_from_file_location("aevora_telemetry", TELEMETRY_PATH)
assert telemetry_spec and telemetry_spec.loader
telemetry = importlib.util.module_from_spec(telemetry_spec)
telemetry_spec.loader.exec_module(telemetry)


class HardwareBoundaryTests(unittest.TestCase):
    def test_live_partition_marks_parent_disk_uninstallable(self):
        payload = {
            "blockdevices": [{
                "type": "disk",
                "name": "sdb",
                "path": "/dev/sdb",
                "size": 16_000_000,
                "rm": True,
                "ro": False,
                "children": [{
                    "type": "part",
                    "path": "/dev/sdb1",
                    "mountpoints": ["/run/live/medium"],
                }],
            }, {
                "type": "disk",
                "name": "nvme0n1",
                "path": "/dev/nvme0n1",
                "size": 100_000_000,
                "rm": False,
                "ro": False,
                "children": [{
                    "type": "part",
                    "path": "/dev/nvme0n1p1",
                    "mountpoints": ["/"],
                }],
            }],
        }
        devices = disk_inventory(payload, live_mode=True)
        self.assertTrue(devices[0]["boot_media"])
        self.assertTrue(devices[1]["boot_media"])
        installed_devices = disk_inventory(payload, live_mode=False)
        self.assertFalse(installed_devices[1]["boot_media"])
        self.assertEqual([item["name"] for item in installable_devices(installed_devices)], ["nvme0n1"])

    def test_validation_rejects_unsafe_radio_inputs(self):
        with self.assertRaises(Exception):
            validate_ssid("bad\nssid")
        with self.assertRaises(Exception):
            address("00:11:22:33:44")

    def test_boot_flags_are_exact_tokens(self):
        self.assertEqual(
            telemetry.parse_boot_parameters("root=/dev/sda aevora.install=1"),
            {"install_requested": True, "hardware_test_requested": False, "safe_graphics_requested": False},
        )
        self.assertFalse(telemetry.parse_boot_parameters("aevora.install=10")["install_requested"])


if __name__ == "__main__":
    unittest.main()