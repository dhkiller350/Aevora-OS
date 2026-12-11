"""Safe block-device inventory helpers shared by telemetry and the installer."""

from __future__ import annotations

from typing import Iterable


LIVE_MOUNTPOINTS = {"/run/live/medium", "/run/live", "/lib/live/mount/medium"}


def _mountpoints(node: dict) -> set[str]:
    return {str(value) for value in node.get("mountpoints") or [] if value}


def _descendant_mountpoints(node: dict) -> set[str]:
    mounts = _mountpoints(node)
    for child in node.get("children") or []:
        mounts.update(_descendant_mountpoints(child))
    return mounts


def _descendant_paths(node: dict) -> set[str]:
    paths = {str(node.get("path"))} if node.get("path") else set()
    for child in node.get("children") or []:
        paths.update(_descendant_paths(child))
    return paths


def disk_inventory(
    payload: dict,
    *,
    live_mode: bool = False,
    live_sources: Iterable[str] = (),
) -> list[dict[str, object]]:
    """Flatten physical disks and mark a parent if any child is live media."""
    source_paths = {str(path) for path in live_sources if path}
    devices: list[dict[str, object]] = []
    for node in payload.get("blockdevices") or []:
        if node.get("type") != "disk":
            continue
        mounts = _descendant_mountpoints(node)
        paths = _descendant_paths(node)
        boot_media = bool(mounts & LIVE_MOUNTPOINTS)
        if live_mode and "/" in mounts:
            boot_media = True
        if paths & source_paths:
            boot_media = True
        devices.append(
            {
                "name": node.get("name"),
                "path": node.get("path"),
                "model": node.get("model"),
                "size_bytes": node.get("size"),
                "transport": node.get("tran"),
                "filesystem": node.get("fstype"),
                "mountpoints": sorted(mounts),
                "removable": bool(node.get("rm")),
                "read_only": bool(node.get("ro")),
                "boot_media": boot_media,
            }
        )
    return devices


def installable_devices(devices: list[dict[str, object]]) -> list[dict[str, object]]:
    return [
        device
        for device in devices
        if not device.get("boot_media")
        and not device.get("read_only")
        and int(device.get("size_bytes") or 0) > 0
    ]