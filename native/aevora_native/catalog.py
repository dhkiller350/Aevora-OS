"""Curated Aevora App Center catalog backed by Debian's APT.

Only packages from the official Debian archive are offered: the Aevora
package repository has no published signing key, so its entries are shown
as unavailable instead of being installed without verification.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

DEFAULT_CATALOG = Path("/usr/share/aevora/catalog.json")
PACKAGE_NAME = re.compile(r"^[a-z0-9][a-z0-9+.-]{0,99}$")
ARCHITECTURE = "amd64"


class CatalogError(ValueError):
    """The catalog file is missing or malformed."""


@dataclass(frozen=True)
class CatalogEntry:
    id: str
    name: str
    description: str
    category: str
    package: str
    source: str
    installable: bool
    removable: bool

    @property
    def available(self) -> bool:
        return self.source == "debian" and self.installable


def load_catalog(path: str | os.PathLike[str] = DEFAULT_CATALOG,
                 architecture: str = ARCHITECTURE) -> list[CatalogEntry]:
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as error:
        raise CatalogError(f"App catalog is unavailable: {error}") from error
    except json.JSONDecodeError as error:
        raise CatalogError(f"App catalog is not valid JSON: {error}") from error
    packages = document.get("packages") if isinstance(document, dict) else None
    if not isinstance(packages, list):
        raise CatalogError("App catalog has no package list.")

    entries: list[CatalogEntry] = []
    seen: set[str] = set()
    for raw in packages:
        if not isinstance(raw, dict) or raw.get("type") != "apt":
            continue
        package = raw.get("aptPackage")
        if not isinstance(package, str) or not PACKAGE_NAME.match(package):
            raise CatalogError(f"Invalid APT package name in catalog: {package!r}")
        architectures = raw.get("architecture") or []
        if architecture not in architectures or package in seen:
            continue
        seen.add(package)
        entries.append(
            CatalogEntry(
                id=str(raw.get("id") or package),
                name=str(raw.get("name") or package),
                description=str(raw.get("description") or ""),
                category=str(raw.get("category") or "Other"),
                package=package,
                source=str(raw.get("source") or ""),
                installable=raw.get("installable") is True,
                removable=raw.get("removable") is True,
            )
        )
    return sorted(entries, key=lambda entry: (entry.category, entry.name.lower()))


Runner = Callable[[list[str]], subprocess.CompletedProcess]


def _run(command: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(command, capture_output=True, text=True, check=False)


def is_installed(package: str, runner: Runner = _run) -> bool:
    if not PACKAGE_NAME.match(package):
        raise CatalogError(f"Invalid APT package name: {package!r}")
    result = runner(["dpkg-query", "-W", "-f=${Status}", package])
    return result.returncode == 0 and result.stdout.strip().endswith(" installed")


# The package name is passed as a positional parameter, never interpolated
# into the shell text, and has already matched PACKAGE_NAME.
_INSTALL_SCRIPT = (
    'apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y "$1"'
)
_REMOVE_SCRIPT = 'DEBIAN_FRONTEND=noninteractive apt-get remove -y "$1"'


def install_command(entry: CatalogEntry) -> list[str]:
    if not entry.available:
        raise CatalogError(f"{entry.name} is not available from the Debian archive.")
    return ["pkexec", "/bin/sh", "-c", _INSTALL_SCRIPT, "aevora-app-center", entry.package]


def remove_command(entry: CatalogEntry) -> list[str]:
    if not entry.removable:
        raise CatalogError(f"{entry.name} cannot be removed from the App Center.")
    return ["pkexec", "/bin/sh", "-c", _REMOVE_SCRIPT, "aevora-app-center", entry.package]


def describe_failure(result: subprocess.CompletedProcess) -> str:
    if result.returncode in (126, 127):
        return "Authorization was cancelled or denied."
    lines = [line for line in (result.stderr or result.stdout or "").splitlines() if line.strip()]
    tail = "\n".join(lines[-6:])
    return f"APT exited with status {result.returncode}.\n{tail}".strip()
