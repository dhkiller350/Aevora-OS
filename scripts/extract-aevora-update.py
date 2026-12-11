#!/usr/bin/env python3
"""Safely extract Debian packages from an Aevora update ZIP."""

from __future__ import annotations

import argparse
import re
import stat
import sys
import zipfile
from pathlib import Path, PurePosixPath


MAX_ARCHIVE_FILES = 500
MAX_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024
PACKAGE_FILENAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9+_.:~-]*\.deb$")


def extract_packages(archive_path: Path, destination: Path) -> list[Path]:
    if destination.exists() and any(destination.iterdir()):
        raise ValueError(f"destination must be empty: {destination}")
    destination.mkdir(parents=True, exist_ok=True)

    extracted: list[Path] = []
    names: set[str] = set()
    total_size = 0
    try:
        with zipfile.ZipFile(archive_path) as archive:
            members = archive.infolist()
            if len(members) > MAX_ARCHIVE_FILES:
                raise ValueError(f"archive contains more than {MAX_ARCHIVE_FILES} entries")
            for member in members:
                name = member.filename
                path = PurePosixPath(name)
                if (
                    not name
                    or path.is_absolute()
                    or "\\" in name
                    or any(part in {"", ".", ".."} for part in name.rstrip("/").split("/"))
                ):
                    raise ValueError(f"unsafe archive path: {name!r}")
                mode = member.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise ValueError(f"symbolic links are not allowed: {name}")
                if member.is_dir():
                    continue
                if not name.endswith(".deb"):
                    raise ValueError(f"only .deb files are allowed in an update ZIP: {name}")
                filename = path.name
                if not PACKAGE_FILENAME.fullmatch(filename):
                    raise ValueError(f"unsafe Debian package filename: {filename!r}")
                if filename in names:
                    raise ValueError(f"duplicate package filename: {filename}")
                names.add(filename)
                total_size += member.file_size
                if member.file_size < 1 or total_size > MAX_UNCOMPRESSED_BYTES:
                    raise ValueError("archive is empty or exceeds the 2 GiB unpacked size limit")

                target = destination / filename
                written = 0
                with archive.open(member) as source, target.open("xb") as output:
                    while chunk := source.read(1024 * 1024):
                        written += len(chunk)
                        if written > member.file_size or written > MAX_UNCOMPRESSED_BYTES:
                            raise ValueError(f"invalid or oversized package entry: {name}")
                        output.write(chunk)
                if written != member.file_size:
                    raise ValueError(f"truncated package entry: {name}")
                target.chmod(0o644)
                extracted.append(target)
    except (OSError, zipfile.BadZipFile, RuntimeError) as error:
        raise ValueError(f"could not safely read update ZIP: {error}") from error

    if not extracted:
        raise ValueError("update ZIP must contain at least one .deb package")
    return extracted


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        packages = extract_packages(args.archive, args.destination)
    except ValueError as error:
        print(f"[extract-aevora-update] ERROR: {error}", file=sys.stderr)
        return 1
    print(f"[extract-aevora-update] Extracted {len(packages)} Debian package(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
