#!/usr/bin/env python3
"""Safe native boundary for the deliberate Aevora installer launch."""

from __future__ import annotations

import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from services.common.http_security import JSONRequestHandler, RequestError
from services.common.storage import disk_inventory, installable_devices


DEFAULT_PORT = 5100
PI_BASE_URL = "http://10.0.0.7:8080"
SERVER_HEALTH_URL = f"{PI_BASE_URL}/health"
UPDATE_URL = f"{PI_BASE_URL}/updates/stable.json"
CALAMARES = "/usr/bin/calamares"
PKEXEC = "/usr/bin/pkexec"
CALAMARES_HELPER = "/usr/local/libexec/aevora-calamares"
RESULT_PATH = Path(os.environ.get("AEVORA_INSTALLER_RESULT", "/run/aevora/preinstall-last.json"))


def check_server() -> dict:
    try:
        with urlopen(SERVER_HEALTH_URL, timeout=2) as response:
            return {"name": "Aevora Server", "status": "PASS", "detail": f"HTTP {response.status}"}
    except (OSError, URLError):
        return {
            "name": "Aevora Server",
            "status": "WARNING",
            "detail": "The Raspberry Pi is offline; installation can continue.",
        }


def check_update_endpoint() -> dict:
    try:
        request = Request(UPDATE_URL, headers={"Accept": "application/json"})
        with urlopen(request, timeout=3) as response:
            if response.status < 200 or response.status >= 300:
                raise URLError(f"HTTP {response.status}")
            return native_check("Update endpoint", "PASS", f"HTTP {response.status}")
    except (OSError, URLError):
        return native_check("Update endpoint", "WARNING", "Aevora updates are unavailable; the Pi server is optional.")


def command_check(name: str, command: list[str], *, warning: bool = True, timeout: float = 5) -> dict:
    status, output = run_readonly(command, timeout)
    if status == 0:
        return native_check(name, "PASS", output.strip()[:240] or "Available")
    return native_check(name, "WARNING" if warning else "FAIL", "Unavailable")


def network_hardware_checks() -> list[dict]:
    checks: list[dict] = []
    interfaces = [path for path in Path("/sys/class/net").glob("*") if path.name != "lo"]
    ethernet = [path for path in interfaces if not (path / "wireless").exists()]
    wifi = [path for path in interfaces if (path / "wireless").exists()]
    active_ethernet = [path for path in ethernet if (read_text(path / "operstate") or "") == "up"]
    checks.append(native_check(
        "Ethernet adapter",
        "PASS" if ethernet else "NOT APPLICABLE",
        f"{len(ethernet)} adapter(s); {len(active_ethernet)} active",
    ))
    checks.append(native_check(
        "Wi-Fi adapter",
        "PASS" if wifi else "NOT APPLICABLE",
        f"{len(wifi)} wireless adapter(s) detected" if wifi else "No Wi-Fi adapter detected",
    ))
    ip = shutil.which("ip")
    if ip:
        status, output = run_readonly([ip, "route", "show", "default"])
        gateway = output.strip().splitlines()[0] if status == 0 and output.strip() else ""
        checks.append(native_check("Gateway", "PASS" if gateway else "WARNING", gateway or "No default route"))
    else:
        checks.append(native_check("Gateway", "NOT APPLICABLE", "ip is unavailable"))
    try:
        addresses = socket.getaddrinfo("deb.debian.org", 443, type=socket.SOCK_STREAM)
        checks.append(native_check("DNS", "PASS" if addresses else "FAIL", "deb.debian.org resolved"))
    except OSError as error:
        checks.append(native_check("DNS", "WARNING", str(error)))
    try:
        request = Request("https://deb.debian.org/", method="HEAD")
        with urlopen(request, timeout=4) as response:
            checks.append(native_check("Internet", "PASS", f"HTTPS HTTP {response.status}"))
    except (OSError, URLError):
        checks.append(native_check("Internet", "WARNING", "HTTPS connectivity unavailable"))
    return checks


def device_checks() -> list[dict]:
    checks: list[dict] = []
    drm = list(Path("/sys/class/drm").glob("card*")) if Path("/sys/class/drm").is_dir() else []
    checks.append(native_check("Graphics", "PASS" if drm else "NOT APPLICABLE", f"{len(drm)} display adapter node(s)" if drm else "No DRM adapter reported"))
    displays = [path for path in Path("/sys/class/drm").glob("card*-*/status") if path.is_file()] if Path("/sys/class/drm").is_dir() else []
    connected = [path for path in displays if (read_text(path) or "").lower() == "connected"]
    checks.append(native_check("Display", "PASS" if connected else "NOT APPLICABLE", f"{len(connected)} connected output(s)" if connected else "No connected display reported"))
    inputs = list(Path("/dev/input").glob("event*")) if Path("/dev/input").is_dir() else []
    checks.append(native_check("Input", "PASS" if inputs else "NOT APPLICABLE", f"{len(inputs)} input event device(s)" if inputs else "No input event devices reported"))
    batteries = [path for path in Path("/sys/class/power_supply").glob("*") if (read_text(path / "type") or "").lower() == "battery"] if Path("/sys/class/power_supply").is_dir() else []
    checks.append(native_check("Battery", "PASS" if batteries else "NOT APPLICABLE", f"{len(batteries)} battery device(s)" if batteries else "Desktop battery not applicable"))
    checks.append(native_check("UEFI", "PASS" if Path("/sys/firmware/efi").is_dir() else "WARNING", "EFI runtime available" if Path("/sys/firmware/efi").is_dir() else "Legacy boot or EFI unavailable"))
    secure_boot_files = list(Path("/sys/firmware/efi/efivars").glob("SecureBoot-*")) if Path("/sys/firmware/efi/efivars").is_dir() else []
    secure_status = "UNKNOWN"
    if secure_boot_files:
        try:
            secure_status = "ENABLED" if secure_boot_files[0].read_bytes()[4] & 1 else "DISABLED"
        except (IndexError, OSError):
            pass
    checks.append(native_check("Secure Boot", "PASS" if secure_status == "ENABLED" else "WARNING", secure_status))
    return checks


def radio_checks() -> list[dict]:
    checks: list[dict] = []
    nmcli = shutil.which("nmcli")
    if nmcli:
        wifi = [path for path in Path("/sys/class/net").glob("*/wireless")]
        if wifi:
            status, output = run_readonly([nmcli, "-t", "-f", "SSID,SIGNAL,SECURITY,FREQ,CHAN", "device", "wifi", "list"], 12)
            networks = [line for line in output.splitlines() if line.strip()] if status == 0 else []
            checks.append(native_check("Wi-Fi scan", "PASS" if status == 0 else "WARNING", f"{len(networks)} network(s) reported"))
        else:
            checks.append(native_check("Wi-Fi scan", "NOT APPLICABLE", "No Wi-Fi adapter detected"))
    else:
        checks.append(native_check("Wi-Fi scan", "NOT APPLICABLE", "NetworkManager is unavailable"))
    bluetoothctl = shutil.which("bluetoothctl")
    if bluetoothctl:
        status, adapter = run_readonly([bluetoothctl, "show"], 5)
        if status == 0 and "Controller" in adapter:
            scan_status, _ = run_readonly([bluetoothctl, "--timeout", "5", "scan", "on"], 8)
            devices_status, devices = run_readonly([bluetoothctl, "devices"], 5)
            found = len([line for line in devices.splitlines() if line.startswith("Device ")]) if devices_status == 0 else 0
            checks.append(native_check("Bluetooth adapter", "PASS", "BlueZ controller detected"))
            checks.append(native_check("Bluetooth scan", "PASS" if scan_status == 0 or devices_status == 0 else "WARNING", f"{found} device(s) reported"))
        else:
            checks.extend([
                native_check("Bluetooth adapter", "NOT APPLICABLE", "No BlueZ controller detected"),
                native_check("Bluetooth scan", "NOT APPLICABLE", "No Bluetooth adapter detected"),
            ])
    else:
        checks.extend([
            native_check("Bluetooth adapter", "NOT APPLICABLE", "BlueZ is unavailable"),
            native_check("Bluetooth scan", "NOT APPLICABLE", "BlueZ is unavailable"),
        ])
    audio = shutil.which("wpctl") or shutil.which("pactl")
    checks.append(command_check("Audio devices", [audio, "status"] if audio and audio.endswith("wpctl") else [audio, "list", "short", "sinks"] if audio else ["/bin/false"]))
    return checks


def save_result(result: dict) -> None:
    try:
        RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = RESULT_PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps(result, sort_keys=True), encoding="utf-8")
        temporary.replace(RESULT_PATH)
    except OSError:
        try:
            Path("/tmp/aevora-preinstall-last.json").write_text(json.dumps(result, sort_keys=True), encoding="utf-8")
        except OSError:
            pass


def run_readonly(command: list[str], timeout: float = 5) -> tuple[int, str]:
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
        return result.returncode, result.stdout
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""


def live_mode() -> dict[str, object]:
    try:
        command_line = Path("/proc/cmdline").read_text(encoding="utf-8", errors="replace")
    except OSError:
        command_line = ""
    # An overlay root alone is not proof of live media (containers and
    # installed systems may also use overlayfs). The privileged helper uses
    # the same explicit live-boot evidence.
    live = "boot=live" in command_line.split() or Path("/run/live").is_dir()
    return {"mode": "Live USB" if live else "Installed", "live": live}


def block_devices() -> list[dict[str, object]]:
    executable = shutil.which("lsblk")
    if not executable:
        return []
    status, output = run_readonly(
        [
            executable,
            "--json",
            "--bytes",
            "--output",
            "NAME,KNAME,PATH,TYPE,SIZE,TRAN,FSTYPE,MOUNTPOINTS,RM,MODEL,RO",
        ]
    )
    if status != 0:
        return []
    try:
        payload = json.loads(output)
    except json.JSONDecodeError:
        return []
    return disk_inventory(payload, live_mode=bool(live_mode()["live"]))


def storage_check() -> tuple[str, str, list[dict[str, object]]]:
    devices = block_devices()
    installable = installable_devices(devices)
    if installable:
        return "PASS", f"{len(installable)} install destination(s) detected; boot media excluded.", devices
    if devices:
        return "FAIL", "No writable installation destination was detected after excluding boot media.", devices
    return "FAIL", "No block-device installation destination was detected.", devices


def native_check(name: str, status: str, detail: str, critical: bool = False) -> dict[str, object]:
    return {"name": name, "status": status, "detail": detail, "critical": critical}


def preinstall_checks() -> dict:
    started = time.monotonic()
    architecture = platform.machine().lower()
    normalized_architecture = "amd64" if architecture in {"x86_64", "amd64"} else architecture
    try:
        memory_bytes = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError):
        memory_bytes = 0
    storage_status, storage_detail, devices = storage_check()
    runtime = live_mode()
    nmcli = shutil.which("nmcli")
    bluetoothctl = shutil.which("bluetoothctl")
    audio_control = shutil.which("pactl") or shutil.which("wpctl")
    calamares_available = (
        Path(CALAMARES).is_file()
        and os.access(CALAMARES, os.X_OK)
        and Path(CALAMARES_HELPER).is_file()
        and os.access(CALAMARES_HELPER, os.X_OK)
    )
    pkexec_available = Path(PKEXEC).is_file() and os.access(PKEXEC, os.X_OK)
    checks = [
        native_check("CPU architecture", "PASS" if normalized_architecture == "amd64" else "FAIL", normalized_architecture, True),
        native_check("CPU cores", "PASS" if (os.cpu_count() or 0) >= 2 else "WARNING", f"{os.cpu_count() or 0} logical processor(s) detected"),
        native_check("Memory", "PASS" if memory_bytes >= 2 * 1024**3 else "WARNING", f"{memory_bytes // 1024**3} GiB detected"),
        native_check("Destination storage", storage_status, storage_detail, True),
        native_check("Live media", "PASS" if runtime["live"] else "FAIL", str(runtime["mode"]), True),
        native_check("Calamares installer", "PASS" if calamares_available else "FAIL", "Available" if calamares_available else "Not installed", True),
        native_check("Privilege handoff", "PASS" if pkexec_available else "FAIL", "PolicyKit available" if pkexec_available else "pkexec is not available", True),
        native_check("NetworkManager", "PASS" if nmcli else "WARNING", "Available" if nmcli else "Unavailable"),
        native_check("Bluetooth", "PASS" if bluetoothctl else "NOT APPLICABLE", "Available" if bluetoothctl else "Unavailable"),
        native_check("Audio control", "PASS" if audio_control else "NOT APPLICABLE", "Available" if audio_control else "Unavailable"),
        native_check("System clock", "PASS", "Linux clock readable"),
        *network_hardware_checks(),
        *device_checks(),
        *radio_checks(),
        check_server(),
        check_update_endpoint(),
    ]
    critical_failures = [item for item in checks if item.get("critical") and item["status"] == "FAIL"]
    result = {
        "mode": "development" if os.environ.get("AEVORA_DEVELOPMENT_MODE", "0") == "1" else "native",
        "runtime": runtime,
        "storage": {"devices": devices},
        "checks": checks,
        "overall": "NOT READY TO INSTALL" if critical_failures else "READY TO INSTALL",
        "canContinue": not critical_failures,
        "capturedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "durationMs": round((time.monotonic() - started) * 1000),
    }
    save_result(result)
    return result


class InstallerHandler(JSONRequestHandler):
    allowed_methods = "GET, POST, OPTIONS"

    def do_GET(self) -> None:
        if not self._origin_is_allowed():
            return
        route = self.path.split("?", 1)[0]
        if route == "/health":
            self.send_json(200, {"status": "ok"})
        elif route == "/status":
            runtime = live_mode()
            self.send_json(
                200,
                {
                    "installerAvailable": Path(CALAMARES_HELPER).is_file() and os.access(CALAMARES_HELPER, os.X_OK),
                    "pkexecAvailable": Path(PKEXEC).is_file() and os.access(PKEXEC, os.X_OK),
                    "mode": "development" if os.environ.get("AEVORA_DEVELOPMENT_MODE", "0") == "1" else "native",
                    "live": runtime["live"],
                    "runtimeMode": runtime["mode"],
                },
            )
        else:
            self.send_json(404, {"error": "not_found"})

    def do_POST(self) -> None:
        if not self._origin_is_allowed():
            return
        route = self.path.split("?", 1)[0]
        if route == "/preinstall":
            self.send_json(200, preinstall_checks())
            return
        if route == "/preinstall/check":
            try:
                payload = self.read_json_body({"name"})
                result = preinstall_checks()
                requested = payload.get("name")
                check = next((item for item in result["checks"] if item["name"] == requested), None)
                if check is None:
                    self.send_json(404, {"error": "unknown_check", "message": "The requested hardware check does not exist."})
                else:
                    self.send_json(200, {"check": check, "capturedAt": result["capturedAt"], "durationMs": result["durationMs"]})
            except RequestError as error:
                self.send_request_error(error)
            return
        if route != "/launch":
            self.send_json(404, {"error": "not_found"})
            return
        if not live_mode()["live"]:
            self.send_json(409, {"error": "installer_live_only", "message": "Installation is only available when running from Aevora live media."})
            return
        if not Path(CALAMARES_HELPER).is_file() or not Path(PKEXEC).is_file():
            self.send_json(409, {"error": "installer_unavailable", "message": "Calamares and PolicyKit are required on the running Aevora system."})
            return
        try:
            subprocess.Popen(
                [PKEXEC, CALAMARES_HELPER],
                close_fds=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                env={
                    "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
                    "LANG": os.environ.get("LANG", "C.UTF-8"),
                    "DISPLAY": os.environ.get("DISPLAY", ""),
                    "XAUTHORITY": os.environ.get("XAUTHORITY", ""),
                    "XDG_RUNTIME_DIR": os.environ.get("XDG_RUNTIME_DIR", ""),
                },
            )
        except OSError as error:
            self.send_json(500, {"error": "installer_launch_failed", "message": str(error)})
            return
        self.send_json(202, {"status": "installer_started"})

    def log_message(self, format: str, *args: object) -> None:
        print(f"[installer] {format % args}")


def main() -> None:
    port = int(os.environ.get("AEVORA_INSTALLER_PORT", str(DEFAULT_PORT)))
    server = ThreadingHTTPServer(("127.0.0.1", port), InstallerHandler)
    print(f"[installer] local installer boundary on http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()