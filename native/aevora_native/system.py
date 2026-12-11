"""System facts for the native Aevora Welcome Center.

Everything here reads the running system directly (os-release, /proc, /sys)
and has no GTK dependency so it can be unit tested on any host.
"""

from __future__ import annotations

import os
import shlex
from dataclasses import dataclass
from pathlib import Path

INSTALL_FLAG = "aevora.install=1"
HARDWARE_TEST_FLAG = "aevora.hardwaretest=1"


def read_os_release(path: str | os.PathLike[str] = "/etc/os-release") -> dict[str, str]:
    """Parse an os-release file; returns an empty mapping when it is absent."""
    values: dict[str, str] = {}
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return values
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, raw = line.split("=", 1)
        try:
            parsed = shlex.split(raw)
        except ValueError:
            continue
        values[key.strip()] = parsed[0] if parsed else ""
    return values


def read_cmdline(path: str | os.PathLike[str] = "/proc/cmdline") -> list[str]:
    try:
        return Path(path).read_text(encoding="utf-8").split()
    except OSError:
        return []


def is_live_session(cmdline: list[str], live_dir: str | os.PathLike[str] = "/run/live") -> bool:
    """True only on Debian live media (live-boot), never on an installed system."""
    return "boot=live" in cmdline or Path(live_dir).is_dir()


@dataclass(frozen=True)
class HardwareFact:
    label: str
    value: str


def _format_bytes(size: int) -> str:
    units = ("B", "KB", "MB", "GB", "TB")
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{size} B"


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def cpu_summary(proc_root: Path) -> str:
    model = ""
    count = 0
    for line in _read(proc_root / "cpuinfo").splitlines():
        if line.startswith("model name") and ":" in line:
            model = model or line.split(":", 1)[1].strip()
        if line.startswith("processor"):
            count += 1
    if not model and not count:
        return "Unknown"
    return f"{model or 'Unknown processor'} ({count} logical CPU{'s' if count != 1 else ''})"


def memory_summary(proc_root: Path) -> str:
    for line in _read(proc_root / "meminfo").splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return _format_bytes(int(parts[1]) * 1024)
    return "Unknown"


def disk_summary(sys_root: Path) -> list[str]:
    disks: list[str] = []
    block = sys_root / "block"
    if not block.is_dir():
        return disks
    for device in sorted(block.iterdir()):
        name = device.name
        if name.startswith(("loop", "ram", "zram", "sr", "fd", "dm-")):
            continue
        sectors = _read(device / "size")
        if not sectors.isdigit() or int(sectors) == 0:
            continue
        removable = _read(device / "removable") == "1"
        model = _read(device / "device" / "model")
        description = f"{name}: {_format_bytes(int(sectors) * 512)}"
        if model:
            description += f" — {model}"
        if removable:
            description += " (removable)"
        disks.append(description)
    return disks


def network_summary(sys_root: Path) -> list[str]:
    interfaces: list[str] = []
    net = sys_root / "class" / "net"
    if not net.is_dir():
        return interfaces
    for interface in sorted(net.iterdir()):
        if interface.name == "lo":
            continue
        kind = "wireless" if (interface / "wireless").exists() else "wired/virtual"
        state = _read(interface / "operstate") or "unknown"
        interfaces.append(f"{interface.name} ({kind}, {state})")
    return interfaces


def graphics_summary(sys_root: Path) -> list[str]:
    cards: list[str] = []
    drm = sys_root / "class" / "drm"
    if not drm.is_dir():
        return cards
    for card in sorted(drm.iterdir()):
        if not card.name.startswith("card") or "-" in card.name:
            continue
        driver_link = card / "device" / "driver"
        driver = os.path.basename(os.path.realpath(driver_link)) if driver_link.exists() else "no driver"
        cards.append(f"{card.name} (driver: {driver})")
    return cards


def hardware_summary(proc_root: str | os.PathLike[str] = "/proc",
                     sys_root: str | os.PathLike[str] = "/sys") -> list[HardwareFact]:
    proc = Path(proc_root)
    sysfs = Path(sys_root)
    firmware = "UEFI" if (sysfs / "firmware" / "efi").is_dir() else "Legacy BIOS"
    facts = [
        HardwareFact("Processor", cpu_summary(proc)),
        HardwareFact("Memory", memory_summary(proc)),
        HardwareFact("Firmware", firmware),
    ]
    for label, values in (
        ("Storage", disk_summary(sysfs)),
        ("Network", network_summary(sysfs)),
        ("Graphics", graphics_summary(sysfs)),
    ):
        facts.append(HardwareFact(label, "; ".join(values) if values else "None detected"))
    return facts


def welcome_hidden_marker(home: str | os.PathLike[str] | None = None) -> Path:
    config_home = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        str(home or os.path.expanduser("~")), ".config"
    )
    return Path(config_home) / "aevora" / "welcome-hidden"
