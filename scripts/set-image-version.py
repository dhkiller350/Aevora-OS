#!/usr/bin/env python3
"""Apply a validated product version to the staged ISO configuration only."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

VERSION_PATTERN = re.compile(r"[0-9]+(?:\.[0-9]+){1,3}\Z")


def versioned_text(source: str, source_version: str, target_version: str) -> str:
    replacements = (
        (f"Aevora OS {source_version}", f"Aevora OS {target_version}"),
        (f'VERSION_ID="{source_version}"', f'VERSION_ID="{target_version}"'),
        (f'VERSION="{source_version} (Trixie)"', f'VERSION="{target_version} (Trixie)"'),
        (f'version:             "{source_version}"', f'version:             "{target_version}"'),
    )
    result = source
    for old, new in replacements:
        if old in source:
            result = result.replace(old, new)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config_root", type=Path)
    parser.add_argument("source_version")
    parser.add_argument("target_version")
    parser.add_argument("metadata_file", type=Path)
    args = parser.parse_args()
    if not VERSION_PATTERN.fullmatch(args.source_version) or len(args.source_version) > 20:
        parser.error("source version must contain 2 to 4 numeric segments and be at most 20 characters")
    if not VERSION_PATTERN.fullmatch(args.target_version) or len(args.target_version) > 20:
        parser.error("target version must contain 2 to 4 numeric segments and be at most 20 characters")

    files = (
        args.config_root / "hooks/live/9400-aevora-branding.hook.chroot",
        args.config_root / "includes.binary/aevora-release.txt",
        args.config_root / "includes.chroot/usr/share/calamares/branding/aevora/branding.desc",
    )
    updates: list[tuple[Path, str]] = []
    for path in files:
        if not path.is_file():
            raise SystemExit(f"[set-image-version] ERROR: staged version file is missing: {path}")
        original = path.read_text(encoding="utf-8")
        updated = versioned_text(original, args.source_version, args.target_version)
        if args.target_version != args.source_version and updated == original:
            raise SystemExit(
                f"[set-image-version] ERROR: no version fields matched in staged file: {path}"
            )
        updates.append((path, updated))

    if not args.metadata_file.is_file():
        raise SystemExit(
            f"[set-image-version] ERROR: staged version metadata is missing: {args.metadata_file}"
        )
    metadata = json.loads(args.metadata_file.read_text(encoding="utf-8"))
    if metadata.get("version") != args.source_version:
        raise SystemExit(
            "[set-image-version] ERROR: staged version metadata does not match version.json."
        )
    metadata["version"] = args.target_version
    metadata["displayName"] = f'{metadata.get("product", "Aevora OS")} {args.target_version}'
    updates.append((args.metadata_file, json.dumps(metadata, indent=2) + "\n"))

    for path, content in updates:
        path.write_text(content, encoding="utf-8")
    print(
        f"[set-image-version] Staged image version "
        f"{args.source_version} -> {args.target_version}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
