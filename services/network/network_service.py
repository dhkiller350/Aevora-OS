#!/usr/bin/env python3
"""Controlled NetworkManager backend for Aevora Wi-Fi and Ethernet."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen
from urllib.parse import parse_qs, urlparse


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from services.common.http_security import JSONRequestHandler, RequestError


DEFAULT_PORT = 5120
NMCLI = "/usr/bin/nmcli"
IP = "/usr/sbin/ip"
SAFE_INTERFACE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
SAFE_UUID = re.compile(r"^[0-9a-fA-F-]{8,64}$")
SAFE_MAC = re.compile(r"^[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}$")
BLUETOOTHCTL = "/usr/bin/bluetoothctl"
AIRPLANE_STATE: dict[str, object] | None = None


class NetworkManagerError(RuntimeError):
    """A safe error from a controlled native command."""


def executable(path: str) -> str | None:
    if Path(path).is_file() and os.access(path, os.X_OK):
        return path
    return shutil.which(Path(path).name)


def split_nmcli_line(line: str) -> list[str]:
    fields: list[str] = []
    current: list[str] = []
    escaped = False
    for character in line:
        if escaped:
            current.append(character)
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == ":":
            fields.append("".join(current))
            current = []
        else:
            current.append(character)
    if escaped:
        current.append("\\")
    fields.append("".join(current))
    return fields


def run_command(command: list[str], timeout: float = 10.0) -> str:
    if not command or command[0] not in {NMCLI, IP, shutil.which("nmcli"), shutil.which("ip")}:
        raise NetworkManagerError("Refused an unapproved network command.")
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise NetworkManagerError("The native network command was unavailable or timed out.") from error
    if result.returncode != 0:
        raise NetworkManagerError("NetworkManager rejected the requested operation.")
    return result.stdout


def run_nmcli(*arguments: str, timeout: float = 10.0) -> str:
    command = executable(NMCLI)
    if not command:
        raise NetworkManagerError("NetworkManager is unavailable on this system.")
    return run_command([command, *arguments], timeout=timeout)


def run_ip(*arguments: str, timeout: float = 5.0) -> str:
    command = executable(IP)
    if not command:
        raise NetworkManagerError("The Linux ip utility is unavailable on this system.")
    return run_command([command, *arguments], timeout=timeout)


def parse_rows(output: str, fields: list[str]) -> list[dict[str, str]]:
    rows = []
    for line in output.splitlines():
        if not line.strip():
            continue
        values = split_nmcli_line(line)
        values += [""] * max(0, len(fields) - len(values))
        rows.append(dict(zip(fields, values)))
    return rows


def validate_interface(value: object) -> str:
    if not isinstance(value, str) or not SAFE_INTERFACE.fullmatch(value):
        raise RequestError("invalid_interface", "The network interface name is invalid.")
    return value


def validate_ssid(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 32 or any(ord(char) < 32 for char in value):
        raise RequestError("invalid_ssid", "SSID must contain 1 to 32 printable characters.")
    return value


def validate_password(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 256 or any(ord(char) < 32 for char in value):
        raise RequestError("invalid_password", "Wi-Fi password contains unsupported characters or is too long.")
    return value


def validate_uuid(value: object) -> str:
    if not isinstance(value, str) or not SAFE_UUID.fullmatch(value):
        raise RequestError("invalid_connection_id", "The connection identifier is invalid.")
    return value


def read_device_status() -> list[dict[str, str]]:
    fields = ["device", "type", "state", "connection"]
    return parse_rows(run_nmcli("-t", "-f", ",".join(fields), "device", "status"), fields)


def read_wifi_scan() -> list[dict[str, str]]:
    fields = ["in_use", "ssid", "signal", "security", "frequency", "channel", "bssid"]
    rows = parse_rows(run_nmcli("-t", "-f", ",".join(fields), "device", "wifi", "list"), fields)
    return [
        {
            **row,
            "signal": int(row["signal"]) if row["signal"].isdigit() else None,
            "frequency": row["frequency"] or None,
            "channel": row["channel"] or None,
            "hidden": not bool(row["ssid"]),
        }
        for row in rows
    ]


def read_ip_details() -> dict[str, object]:
    details: dict[str, object] = {"addresses": [], "default_gateway": None}
    try:
        addresses = json.loads(run_ip("-j", "address", "show"))
        details["addresses"] = [
            {
                "interface": item.get("ifname"),
                "mac": item.get("address"),
                "state": item.get("operstate"),
                "ipv4": [address.get("local") for address in item.get("addr_info", []) if address.get("family") == "inet"],
                "ipv6": [address.get("local") for address in item.get("addr_info", []) if address.get("family") == "inet6"],
            }
            for item in addresses
            if item.get("ifname") != "lo"
        ]
        routes = json.loads(run_ip("-j", "route", "show", "default"))
        details["default_gateway"] = next((route.get("gateway") for route in routes if route.get("gateway")), None)
    except (NetworkManagerError, json.JSONDecodeError, TypeError):
        pass
    return details


def read_connections() -> list[dict[str, str]]:
    fields = ["uuid", "type", "name", "autoconnect"]
    return parse_rows(run_nmcli("-t", "-f", ",".join(fields), "connection", "show"), fields)


def bluetooth_power(enabled: bool) -> None:
    command = executable(BLUETOOTHCTL)
    if not command:
        raise NetworkManagerError("BlueZ is unavailable on this system.")
    try:
        result = subprocess.run(
            [command, "power", "on" if enabled else "off"],
            check=False,
            capture_output=True,
            text=True,
            timeout=8,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise NetworkManagerError("Bluetooth radio control timed out.") from error
    if result.returncode != 0:
        raise NetworkManagerError("Bluetooth rejected the radio change.")


def bluetooth_power_state() -> bool | None:
    command = executable(BLUETOOTHCTL)
    if not command:
        return None
    status, output = 0, ""
    try:
        result = subprocess.run(
            [command, "show"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
            stdin=subprocess.DEVNULL,
        )
        status, output = result.returncode, result.stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    if status != 0 or "Controller" not in output:
        return None
    for line in output.splitlines():
        if line.strip().lower().startswith("powered:"):
            return line.split(":", 1)[1].strip().lower() == "yes"
    return None


def set_airplane_mode(enabled: bool) -> dict[str, object]:
    global AIRPLANE_STATE
    if enabled:
        if AIRPLANE_STATE is None:
            AIRPLANE_STATE = {
                "wifi": run_nmcli("radio", "wifi").strip().lower() == "enabled",
                "bluetooth": bluetooth_power_state(),
            }
        run_nmcli("radio", "wifi", "off")
        if AIRPLANE_STATE["bluetooth"] is not None:
            bluetooth_power(False)
        return {"enabled": True, "ethernet": "unchanged"}
    previous = AIRPLANE_STATE or {"wifi": True, "bluetooth": None}
    run_nmcli("radio", "wifi", "on" if previous["wifi"] else "off")
    if previous["bluetooth"] is not None:
        bluetooth_power(bool(previous["bluetooth"]))
    AIRPLANE_STATE = None
    return {"enabled": False, "ethernet": "unchanged"}


def status() -> dict[str, object]:
    general = parse_rows(run_nmcli("-t", "-f", "STATE,CONNECTIVITY", "general"))
    radio = run_nmcli("-t", "radio", "wifi").strip()
    devices = read_device_status()
    return {
        "native": True,
        "network_manager": {
            "state": general[0].get("state") if general else "unknown",
            "connectivity": general[0].get("connectivity") if general else "unknown",
        },
        "wifi": {"radio": radio, "available": any(device.get("type") == "wifi" for device in devices)},
        "devices": devices,
        "ip": read_ip_details(),
        "connections": read_connections(),
        "airplane_mode": AIRPLANE_STATE is not None,
    }


def diagnostics() -> dict[str, object]:
    checks: list[dict[str, object]] = []

    def check(name: str, callback, warning: bool = False) -> None:
        try:
            detail = callback()
            checks.append({"name": name, "status": "WARNING" if warning else "PASS", "detail": detail})
        except (NetworkManagerError, OSError, URLError, socket.gaierror) as error:
            checks.append({"name": name, "status": "WARNING" if warning else "FAIL", "detail": str(error)})

    check("NetworkManager", lambda: status()["network_manager"])
    check("Adapter state", lambda: status()["devices"])
    check("Default route", lambda: read_ip_details()["default_gateway"])
    check("DNS resolution", lambda: socket.getaddrinfo("deb.debian.org", 443, type=socket.SOCK_STREAM), warning=True)
    check(
        "HTTPS internet",
        lambda: urlopen(Request("https://deb.debian.org/", method="HEAD"), timeout=4).status,
        warning=True,
    )
    pi_url = os.environ.get("AEVORA_SERVER_HEALTH_URL", "http://10.0.0.7:8080/health")
    if not pi_url.startswith("http://10.0.0.7:8080/"):
        pi_url = "http://10.0.0.7:8080/health"
    check("Aevora server", lambda: urlopen(pi_url, timeout=2).status, warning=True)
    return {"checks": checks, "overall": "FAIL" if any(item["status"] == "FAIL" for item in checks) else "PASS"}


class NetworkHandler(JSONRequestHandler):
    allowed_methods = "GET, POST, OPTIONS"

    def do_GET(self) -> None:
        if not self._origin_is_allowed():
            return
        parsed = urlparse(self.path)
        if parse_qs(parsed.query, keep_blank_values=True):
            self.send_json(400, {"error": "invalid_query", "message": "Network endpoints do not accept query parameters."})
            return
        try:
            if parsed.path == "/health":
                self.send_json(200, {"status": "ok", "native": True})
            elif parsed.path in {"/status", "/network"}:
                self.send_json(200, status())
            elif parsed.path in {"/wifi/scan", "/scan"}:
                self.send_json(200, {"networks": read_wifi_scan(), "native": True})
            elif parsed.path == "/diagnostics":
                self.send_json(200, diagnostics())
            elif parsed.path == "/connections":
                self.send_json(200, {"connections": read_connections(), "native": True})
            else:
                self.send_json(404, {"error": "not_found"})
        except NetworkManagerError as error:
            self.send_json(503, {"error": "network_unavailable", "message": str(error)})

    def do_POST(self) -> None:
        if not self._origin_is_allowed():
            return
        route = urlparse(self.path).path
        try:
            if route == "/wifi/rescan":
                run_nmcli("device", "wifi", "rescan")
                self.send_json(202, {"status": "scanning"})
                return
            if route == "/radio":
                payload = self.read_json_body({"enabled"})
                if not isinstance(payload.get("enabled"), bool):
                    raise RequestError("invalid_enabled", "enabled must be boolean.")
                run_nmcli("radio", "wifi", "on" if payload["enabled"] else "off")
                self.send_json(200, {"status": "enabled" if payload["enabled"] else "disabled"})
                return
            if route == "/airplane":
                payload = self.read_json_body({"enabled"})
                if not isinstance(payload.get("enabled"), bool):
                    raise RequestError("invalid_enabled", "enabled must be boolean.")
                self.send_json(200, set_airplane_mode(payload["enabled"]))
                return
            if route == "/wifi/connect":
                payload = self.read_json_body({"ssid", "password", "hidden", "interface"})
                ssid = validate_ssid(payload.get("ssid"))
                password = validate_password(payload.get("password"))
                args = ["device", "wifi", "connect", ssid]
                if password is not None:
                    args += ["password", password]
                if payload.get("hidden") is True:
                    args += ["hidden", "yes"]
                if payload.get("interface") is not None:
                    args += ["ifname", validate_interface(payload["interface"])]
                run_nmcli(*args, timeout=20)
                self.send_json(200, {"status": "connected", "ssid": ssid})
                return
            if route == "/disconnect":
                payload = self.read_json_body({"interface"})
                run_nmcli("device", "disconnect", validate_interface(payload.get("interface")))
                self.send_json(200, {"status": "disconnected"})
                return
            if route == "/reconnect":
                payload = self.read_json_body({"interface"})
                interface = validate_interface(payload.get("interface"))
                run_nmcli("device", "connect", interface, timeout=20)
                self.send_json(200, {"status": "connected", "interface": interface})
                return
            if route == "/forget":
                payload = self.read_json_body({"uuid"})
                run_nmcli("connection", "delete", validate_uuid(payload.get("uuid")))
                self.send_json(200, {"status": "forgotten"})
                return
            if route == "/autoconnect":
                payload = self.read_json_body({"uuid", "enabled"})
                if not isinstance(payload.get("enabled"), bool):
                    raise RequestError("invalid_enabled", "enabled must be boolean.")
                run_nmcli("connection", "modify", validate_uuid(payload.get("uuid")), "connection.autoconnect", "yes" if payload["enabled"] else "no")
                self.send_json(200, {"status": "updated"})
                return
            self.send_json(404, {"error": "not_found"})
        except RequestError as error:
            self.send_request_error(error)
        except NetworkManagerError as error:
            self.send_json(503, {"error": "network_operation_failed", "message": str(error)})

    def log_message(self, format: str, *args: object) -> None:
        print(f"[network] {format % args}")


def main() -> None:
    port = int(os.environ.get("AEVORA_NETWORK_PORT", str(DEFAULT_PORT)))
    server = ThreadingHTTPServer(("127.0.0.1", port), NetworkHandler)
    print(f"[network] native NetworkManager service on http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()