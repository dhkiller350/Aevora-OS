#!/usr/bin/env python3
"""Controlled BlueZ backend using bluetoothctl when D-Bus bindings are unavailable."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from services.common.http_security import JSONRequestHandler, RequestError


DEFAULT_PORT = 5130
ADDRESS = re.compile(r"^[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}$")


class BluetoothError(RuntimeError):
    """A safe native Bluetooth error."""


def run_bluetoothctl(*arguments: str, timeout: float = 12) -> str:
    executable = shutil.which("bluetoothctl")
    if not executable:
        raise BluetoothError("BlueZ bluetoothctl is unavailable on this system.")
    try:
        result = subprocess.run(
            [executable, *arguments],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise BluetoothError("The Bluetooth command was unavailable or timed out.") from error
    if result.returncode != 0:
        raise BluetoothError("BlueZ rejected the requested Bluetooth operation.")
    return result.stdout


def address(value: object) -> str:
    if not isinstance(value, str) or not ADDRESS.fullmatch(value):
        raise RequestError("invalid_device_id", "Bluetooth device ID must be a MAC address.")
    return value.upper()


def parse_devices(output: str) -> list[dict[str, object]]:
    devices = []
    for line in output.splitlines():
        line = line.strip()
        if not line.startswith("Device "):
            continue
        parts = line.split(" ", 2)
        if len(parts) < 2 or not ADDRESS.fullmatch(parts[1]):
            continue
        devices.append({"id": parts[1].upper(), "name": parts[2] if len(parts) > 2 else "Unknown device"})
    return devices


def status() -> dict[str, object]:
    output = run_bluetoothctl("show")
    values: dict[str, str] = {}
    for line in output.splitlines():
        if ":" not in line:
            continue
        key, value = line.strip().split(":", 1)
        values[key.strip().lower()] = value.strip()
    devices = parse_devices(run_bluetoothctl("devices"))
    return {
        "native": True,
        "available": True,
        "adapter": values.get("controller", values.get("name")),
        "powered": values.get("powered", "").lower() == "yes",
        "discoverable": values.get("discoverable", "").lower() == "yes",
        "discovering": values.get("discovering", "").lower() == "yes",
        "devices": devices,
    }


class BluetoothHandler(JSONRequestHandler):
    allowed_methods = "GET, POST, OPTIONS"

    def do_GET(self) -> None:
        if not self._origin_is_allowed():
            return
        parsed = urlparse(self.path)
        if parse_qs(parsed.query, keep_blank_values=True):
            self.send_json(400, {"error": "invalid_query", "message": "Bluetooth endpoints do not accept query parameters."})
            return
        try:
            if parsed.path == "/health":
                self.send_json(200, {"status": "ok", "native": True})
            elif parsed.path in {"/status", "/devices"}:
                self.send_json(200, status())
            elif parsed.path == "/scan":
                run_bluetoothctl("--timeout", "8", "scan", "on", timeout=12)
                self.send_json(200, {"devices": parse_devices(run_bluetoothctl("devices")), "native": True})
            else:
                self.send_json(404, {"error": "not_found"})
        except BluetoothError as error:
            self.send_json(503, {"error": "bluetooth_unavailable", "message": str(error)})

    def do_POST(self) -> None:
        if not self._origin_is_allowed():
            return
        route = urlparse(self.path).path
        try:
            if route == "/radio":
                payload = self.read_json_body({"enabled"})
                if not isinstance(payload.get("enabled"), bool):
                    raise RequestError("invalid_enabled", "enabled must be boolean.")
                run_bluetoothctl("power", "on" if payload["enabled"] else "off")
                self.send_json(200, {"status": "powered" if payload["enabled"] else "disabled"})
                return
            payload = self.read_json_body({"device_id"})
            device = address(payload.get("device_id"))
            operations = {
                "/pair": ("pair", "paired"),
                "/unpair": ("remove", "unpaired"),
                "/connect": ("connect", "connected"),
                "/disconnect": ("disconnect", "disconnected"),
                "/trust": ("trust", "trusted"),
                "/untrust": ("untrust", "untrusted"),
            }
            if route not in operations:
                self.send_json(404, {"error": "not_found"})
                return
            command, result = operations[route]
            run_bluetoothctl(command, device)
            self.send_json(200, {"status": result, "device_id": device})
        except RequestError as error:
            self.send_request_error(error)
        except BluetoothError as error:
            self.send_json(503, {"error": "bluetooth_operation_failed", "message": str(error)})

    def log_message(self, format: str, *args: object) -> None:
        print(f"[bluetooth] {format % args}")


def main() -> None:
    port = int(os.environ.get("AEVORA_BLUETOOTH_PORT", str(DEFAULT_PORT)))
    server = ThreadingHTTPServer(("127.0.0.1", port), BluetoothHandler)
    print(f"[bluetooth] native BlueZ service on http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()