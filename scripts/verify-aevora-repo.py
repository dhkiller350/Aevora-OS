#!/usr/bin/env python3
"""Verify package hashes in a locally GPG-verified Aevora repository."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import re
import sys
from pathlib import Path, PurePosixPath


MAX_PACKAGES_INDEX_BYTES = 512 * 1024 * 1024
SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")


def release_hash(release_text: str, relative_path: str) -> tuple[str, int]:
    in_sha256 = False
    matches: list[tuple[str, int]] = []
    for line in release_text.splitlines():
        if line == "SHA256:":
            in_sha256 = True
            continue
        if line and not line[0].isspace():
            in_sha256 = False
        if not in_sha256:
            continue
        fields = line.split()
        if len(fields) != 3:
            continue
        digest, size_text, path = fields
        if path == relative_path:
            if not SHA256.fullmatch(digest) or not size_text.isdigit():
                raise ValueError(f"invalid SHA256 entry for {relative_path}")
            matches.append((digest.lower(), int(size_text)))
    if len(matches) != 1:
        raise ValueError(f"expected one SHA256 entry for {relative_path}")
    return matches[0]


def sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    return digest.hexdigest(), size


def parse_packages_index(payload: bytes) -> dict[str, str]:
    entries: dict[str, str] = {}
    for paragraph in payload.decode("utf-8", "strict").strip().split("\n\n"):
        fields: dict[str, str] = {}
        for line in paragraph.splitlines():
            if line[:1].isspace():
                continue
            name, separator, value = line.partition(":")
            if separator:
                fields[name] = value.strip()
        filename = fields.get("Filename", "")
        package = fields.get("Package", "")
        version = fields.get("Version", "")
        architecture = fields.get("Architecture", "")
        digest = fields.get("SHA256", "")
        path = PurePosixPath(filename)
        safe_filename = all(
            re.fullmatch(r"[A-Za-z0-9+_.:~-]+", part)
            for part in filename.split("/")
        )
        if (
            not filename
            or path.is_absolute()
            or not safe_filename
            or filename.split("/") != list(path.parts)
            or len(path.parts) != 5
            or path.parts[:2] != ("pool", "main")
            or not filename.endswith(".deb")
            or not re.fullmatch(r"[a-z0-9][a-z0-9+.-]{0,127}", package)
            or not re.fullmatch(r"[0-9][A-Za-z0-9.+:~_-]*", version)
            or architecture not in {"amd64", "all"}
            or not SHA256.fullmatch(digest)
            or path.parts[2] != package[0]
            or path.parts[3] != package
        ):
            raise ValueError(f"invalid package record in signed index: {filename!r}")
        if filename in entries:
            raise ValueError(f"duplicate Filename in signed package index: {filename}")
        entries[filename] = digest.lower()
    if not entries:
        raise ValueError("signed package index contains no packages")
    return entries


def verify_repository(repository: Path, release_file: Path) -> list[Path]:
    repository = repository.resolve(strict=True)
    release_text = release_file.read_text(encoding="utf-8")
    index_relative = "main/binary-amd64/Packages.gz"
    expected_digest, expected_size = release_hash(release_text, index_relative)
    index_path = repository / "dists" / "stable" / "main" / "binary-amd64" / "Packages.gz"
    if index_path.is_symlink() or not index_path.is_file():
        raise ValueError("signed amd64 Packages.gz index is missing or is a symlink")
    actual_digest, actual_size = sha256_file(index_path)
    if (actual_digest, actual_size) != (expected_digest, expected_size):
        raise ValueError("Packages.gz does not match the signed Release metadata")

    try:
        with gzip.open(index_path, "rb") as compressed:
            packages_payload = compressed.read(MAX_PACKAGES_INDEX_BYTES + 1)
    except OSError as error:
        raise ValueError(f"could not read signed Packages.gz: {error}") from error
    if len(packages_payload) > MAX_PACKAGES_INDEX_BYTES:
        raise ValueError("Packages index exceeds the 512 MiB limit")

    indexed = parse_packages_index(packages_payload)
    verified: list[Path] = []
    for relative, expected in indexed.items():
        package_path = repository.joinpath(*PurePosixPath(relative).parts)
        if package_path.is_symlink() or not package_path.is_file():
            raise ValueError(f"signed package file is missing or is a symlink: {relative}")
        try:
            package_path.resolve(strict=True).relative_to(repository)
        except ValueError as error:
            raise ValueError(f"signed package path escapes the repository: {relative}") from error
        actual, _ = sha256_file(package_path)
        if actual != expected:
            raise ValueError(f"package hash does not match the signed index: {relative}")
        verified.append(package_path)

    actual_debs = {
        path.relative_to(repository).as_posix()
        for path in (repository / "pool" / "main").rglob("*.deb")
        if path.is_file() and not path.is_symlink()
    }
    if actual_debs != set(indexed):
        raise ValueError("repository pool and signed Packages index contain different .deb sets")
    return verified


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path)
    parser.add_argument("verified_release", type=Path, help="plaintext Release output from gpgv --output")
    args = parser.parse_args()
    try:
        packages = verify_repository(args.repository, args.verified_release)
    except (OSError, UnicodeError, ValueError) as error:
        print(f"[verify-aevora-repo] ERROR: {error}", file=sys.stderr)
        return 1
    print(f"[verify-aevora-repo] Verified {len(packages)} package file(s) against signed metadata.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
