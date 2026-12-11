"""Read-only local hardware and session telemetry for Aevora OS."""

from __future__ import annotations

import datetime as dt
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from services.common.http_security import JSONRequestHandler
from services.common.storage import disk_inventory, installable_devices


DEFAULT_PORT = 5110
SYS_POWER = Path("/sys/class/power_supply")
SYS_THERMAL = Path("/sys/class/thermal")
SYS_NET = Path("/sys/class/net")
SYS_EFI_VARS = Path("/sys/firmware/efi/efivars")


def read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except (OSError, UnicodeError):
        return None


def read_int(path: Path) -> int | None:
    value = read_text(path)
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def unavailable(reason: str) -> dict[str, object]:
    return {"available": False, "reason": reason}


def read_battery() -> dict[str, object]:
    if not SYS_POWER.is_dir():
        return unavailable("power-supply sysfs is unavailable")

    batteries = [
        path
        for path in SYS_POWER.iterdir()
        if (read_text(path / "type") or "").lower() == "battery"
    ]
    if not batteries:
        return unavailable("no battery was reported by the kernel")

    battery = batteries[0]
    capacity = read_int(battery / "capacity")
    status = read_text(battery / "status")
    health = read_text(battery / "health")
    if capacity is None and status is None:
        return unavailable(f"battery data is incomplete for {battery.name}")

    return {
        "available": True,
        "percent": capacity,
        "status": status or "Unknown",
        "charging": (status or "").lower() in {"charging", "full"},
        "health": health,
        "source": battery.name,
    }


def read_memory() -> dict[str, object]:
    values: dict[str, int] = {}
    meminfo = Path("/proc/meminfo")
    if not meminfo.is_file():
        return unavailable("/proc/meminfo is unavailable")

    for line in meminfo.read_text(encoding="utf-8", errors="replace").splitlines():
        match = re.match(r"^(MemTotal|MemAvailable):\s+(\d+)\s+kB$", line)
        if match:
            values[match.group(1)] = int(match.group(2)) * 1024

    total = values.get("MemTotal")
    available = values.get("MemAvailable")
    if total is None or available is None:
        return unavailable("kernel memory counters are incomplete")

    return {
        "available": True,
        "total_bytes": total,
        "available_bytes": available,
        "used_bytes": max(total - available, 0),
    }


def read_cpu() -> dict[str, object]:
    model = None
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        for line in cpuinfo.read_text(encoding="utf-8", errors="replace").splitlines():
            if ":" in line and line.split(":", 1)[0].strip().lower() in {
                "model name",
                "hardware",
            }:
                model = line.split(":", 1)[1].strip()
                if model:
                    break

    load_1m = None
    loadavg = read_text(Path("/proc/loadavg"))
    if loadavg:
        try:
            load_1m = float(loadavg.split()[0])
        except (IndexError, ValueError):
            pass

    if model is None and load_1m is None:
        return unavailable("kernel CPU telemetry is unavailable")

    return {
        "available": True,
        "model": model,
        "logical_processors": os.cpu_count(),
        "load_1m": load_1m,
    }


def read_temperature() -> dict[str, object]:
    if not SYS_THERMAL.is_dir():
        return unavailable("thermal sysfs is unavailable")

    readings: list[dict[str, object]] = []
    for zone in sorted(SYS_THERMAL.glob("thermal_zone*")):
        raw = read_int(zone / "temp")
        if raw is None:
            continue
        name = read_text(zone / "type") or zone.name
        readings.append({"source": name, "celsius": round(raw / 1000, 1)})

    if not readings:
        return unavailable("no thermal zones reported a reading")

    preferred = next(
        (
            reading
            for reading in readings
            if any(token in str(reading["source"]).lower() for token in ("cpu", "pkg", "x86", "soc"))
        ),
        readings[0],
    )
    return {
        "available": True,
        "celsius": preferred["celsius"],
        "source": preferred["source"],
        "readings": readings,
    }


def read_network() -> dict[str, object]:
    if not SYS_NET.is_dir():
        return unavailable("network sysfs is unavailable")

    interfaces: list[dict[str, object]] = []
    for interface in sorted(SYS_NET.iterdir()):
        if interface.name == "lo":
            continue
        state = read_text(interface / "operstate") or "unknown"
        interfaces.append(
            {
                "name": interface.name,
                "state": state,
                "wireless": (interface / "wireless").exists(),
            }
        )

    default_interface = None
    routes = Path("/proc/net/route")
    if routes.is_file():
        for line in routes.read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
            columns = line.split()
            if len(columns) >= 4 and columns[1] == "00000000":
                default_interface = columns[0]
                break

    connected = any(interface["state"] == "up" for interface in interfaces)
    return {
        "available": True,
        "connected": connected,
        "default_interface": default_interface,
        "interfaces": interfaces,
    }


def read_firmware() -> dict[str, object]:
    dmi_root = Path("/sys/class/dmi/id")
    product = read_text(dmi_root / "product_name")
    vendor = read_text(dmi_root / "sys_vendor")
    version = read_text(dmi_root / "bios_version")
    boot_mode = "UEFI" if Path("/sys/firmware/efi").is_dir() else "Legacy or unavailable"

    secure_boot = None
    if SYS_EFI_VARS.is_dir():
        secure_files = list(SYS_EFI_VARS.glob("SecureBoot-*"))
        if secure_files:
            try:
                secure_boot = bool(secure_files[0].read_bytes()[4] & 1)
            except (IndexError, OSError):
                secure_boot = None

    boot_entries: list[dict[str, str]] = []
    if SYS_EFI_VARS.is_dir():
        order_files = list(SYS_EFI_VARS.glob("BootOrder-*"))
        if order_files:
            try:
                data = order_files[0].read_bytes()[4:]
                order = [int.from_bytes(data[index : index + 2], "little") for index in range(0, len(data) - 1, 2)]
                for boot_id in order:
                    entry_files = list(SYS_EFI_VARS.glob(f"Boot{boot_id:04X}-*"))
                    if not entry_files:
                        continue
                    raw = entry_files[0].read_bytes()[4:]
                    label_bytes = raw[4:]
                    label = label_bytes.decode("utf-16-le", errors="ignore").split("\x00", 1)[0].strip()
                    boot_entries.append(
                        {
                            "id": f"Boot{boot_id:04X}",
                            "name": label or f"UEFI boot entry {boot_id:04X}",
                        }
                    )
            except (OSError, UnicodeError):
                boot_entries = []

    return {
        "available": any(value is not None for value in (product, vendor, version)),
        "vendor": vendor,
        "product": product,
        "bios_version": version,
        "boot_mode": boot_mode,
        "secure_boot": secure_boot,
        "tpm_present": Path("/sys/class/tpm/tpm0").exists(),
        "boot_entries": boot_entries,
    }


def read_storage() -> dict[str, object]:
    executable = shutil.which("lsblk")
    if not executable:
        return unavailable("lsblk is unavailable")
    try:
        result = subprocess.run(
            [
                executable,
                "--json",
                "--bytes",
                "--output",
                "NAME,KNAME,PATH,TYPE,SIZE,TRAN,FSTYPE,MOUNTPOINTS,RM,MODEL,RO",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
            stdin=subprocess.DEVNULL,
        )
        if result.returncode != 0:
            return unavailable("lsblk could not read block devices")
        payload = json.loads(result.stdout)
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return unavailable("block-device telemetry is unavailable")

    command_line = read_text(Path("/proc/cmdline")) or ""
    live = "boot=live" in command_line.split() or Path("/run/live").exists()
    devices = disk_inventory(payload, live_mode=live)
    if not devices:
        return unavailable("no physical block devices were reported")
    return {
        "available": True,
        "devices": devices,
        "installable_devices": installable_devices(devices),
    }


def parse_boot_parameters(command_line: str) -> dict[str, bool]:
    flags = set(command_line.split())
    return {
        "install_requested": "aevora.install=1" in flags,
        "hardware_test_requested": "aevora.hardwaretest=1" in flags,
        "safe_graphics_requested": "aevora.safegraphics=1" in flags,
    }


def read_boot_parameters() -> dict[str, bool]:
    try:
        command_line = Path("/proc/cmdline").read_text(encoding="utf-8", errors="replace")
    except OSError:
        command_line = ""
    return parse_boot_parameters(command_line)


def read_telemetry() -> dict[str, object]:
    now = dt.datetime.now().astimezone()
    uptime = read_text(Path("/proc/uptime"))
    try:
        uptime_seconds = float(uptime.split()[0]) if uptime else None
    except (IndexError, ValueError):
        uptime_seconds = None

    return {
        "status": "ok",
        "mode": "native-linux" if Path("/proc").is_dir() else "development",
        "captured_at": now.isoformat(timespec="seconds"),
        "time": {
            "time": now.strftime("%H:%M"),
            "date": now.strftime("%A, %d %B %Y"),
            "timezone": now.tzname(),
            "unix_seconds": int(time.time()),
        },
        "uptime_seconds": uptime_seconds,
        "battery": read_battery(),
        "cpu": read_cpu(),
        "memory": read_memory(),
        "temperature": read_temperature(),
        "network": read_network(),
        "storage": read_storage(),
        "firmware": read_firmware(),
        "boot": read_boot_parameters(),
        "kernel": platform.release(),
    }


class TelemetryHandler(JSONRequestHandler):
    server_version = "AevoraTelemetry/1.0"
    allowed_methods = "GET, OPTIONS"

    def do_GET(self) -> None:  # noqa: N802
        if not self._origin_is_allowed():
            return
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query, keep_blank_values=True)
        if query:
            self.send_json(400, {"error": "invalid_query", "message": "Telemetry endpoints do not accept query parameters."})
            return
        if parsed.path == "/health":
            self.send_json(200, {"status": "ok", "service": "system-telemetry"})
            return
        if parsed.path in {"/telemetry", "/api/telemetry"}:
            self.send_json(200, read_telemetry())
            return
        self.send_json(404, {"error": "not_found"})

    def log_message(self, format: str, *args: object) -> None:
        print(f"[system-telemetry] {format % args}")


def main() -> None:
    port = int(os.environ.get("AEVORA_TELEMETRY_PORT", str(DEFAULT_PORT)))
    server = ThreadingHTTPServer(("127.0.0.1", port), TelemetryHandler)
    print(f"[system-telemetry] serving read-only telemetry on http://127.0.0.1:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()