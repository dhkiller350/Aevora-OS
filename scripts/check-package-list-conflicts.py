#!/usr/bin/env python3
"""Refuse mutually exclusive BIOS and UEFI GRUB install requests per APT set."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


GRUB_BIOS_PACKAGES = {"grub-pc"}
GRUB_UEFI_PACKAGES = {
    "grub-efi",
    "grub-efi-amd64",
    "grub-efi-amd64-signed",
}


def read_packages(path: Path) -> set[str]:
    packages: set[str] = set()
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if line:
            packages.add(line.split()[0])
    return packages


def package_list_sets(package_list_dir: Path) -> list[tuple[str, set[str]]]:
    """Model live-build's package-list transactions.

    Debian live-build processes each *.list.binary file with a separate
    apt-get --download-only install transaction, so mutually exclusive
    alternatives can be present in different binary lists. Chroot lists are
    treated as one install request to fail closed if a later list is added.
    """
    results: list[tuple[str, set[str]]] = []
    chroot_lists = sorted(package_list_dir.glob("*.list.chroot"))
    if chroot_lists:
        combined: set[str] = set()
        for path in chroot_lists:
            combined.update(read_packages(path))
        results.append((", ".join(path.name for path in chroot_lists), combined))

    for path in sorted(package_list_dir.glob("*.list.binary")):
        results.append((path.name, read_packages(path)))

    return results


def find_conflicts(package_list_dir: Path) -> list[str]:
    conflicts: list[str] = []
    for list_name, packages in package_list_sets(package_list_dir):
        bios = packages & GRUB_BIOS_PACKAGES
        uefi = packages & GRUB_UEFI_PACKAGES
        if bios and uefi:
            conflicts.append(
                f"{list_name}: {', '.join(sorted(bios))} conflicts with "
                f"{', '.join(sorted(uefi))}; place BIOS and UEFI GRUB "
                "packages in separate binary package-list files"
            )
    return conflicts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Aevora source root to inspect",
    )
    root = parser.parse_args().root.resolve()
    package_list_dir = root / "iso" / "config" / "package-lists"
    if not package_list_dir.is_dir():
        print(f"[package-list-check] ERROR: missing {package_list_dir}", file=sys.stderr)
        return 2

    conflicts = find_conflicts(package_list_dir)
    if conflicts:
        for conflict in conflicts:
            print(f"[package-list-check] ERROR: {conflict}", file=sys.stderr)
        return 1

    print("[package-list-check] No mutually exclusive GRUB install requests found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
