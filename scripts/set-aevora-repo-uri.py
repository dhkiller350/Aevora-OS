#!/usr/bin/env python3
"""Validate and set the Aevora APT repository URL in a staged Deb822 source."""

from __future__ import annotations

import ipaddress
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit


def validate_uri(uri: str) -> str:
    if not uri or any(ord(char) < 0x21 or ord(char) == 0x7F for char in uri):
        raise ValueError("repository URI is empty or contains whitespace/control characters")
    try:
        parsed = urlsplit(uri)
        hostname = parsed.hostname
        _ = parsed.port
    except ValueError as error:
        raise ValueError(f"invalid repository URI: {error}") from error
    if (
        parsed.scheme not in {"http", "https"}
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or not parsed.path.endswith("/")
        or not re.fullmatch(r"/[A-Za-z0-9._~/-]*", parsed.path)
        or ".." in parsed.path.split("/")
    ):
        raise ValueError("URI must be http(s)://host/path/ without credentials, query or fragment")
    try:
        ipaddress.ip_address(hostname)
        safe_hostname = True
    except ValueError:
        safe_hostname = bool(re.fullmatch(r"[A-Za-z0-9.-]+", hostname))
    if not safe_hostname:
        raise ValueError("repository URI host contains unsupported characters")
    if parsed.scheme == "http":
        try:
            address = ipaddress.ip_address(hostname)
            local_host = (
                address.is_private
                or address.is_loopback
                or address in ipaddress.ip_network("100.64.0.0/10")
            )
        except ValueError:
            local_host = hostname.lower() in {"localhost"} or hostname.lower().endswith((".local", ".lan", ".internal"))
        if not local_host:
            raise ValueError("public IPs and hostnames must use HTTPS; plain HTTP is allowed only for a private LAN/VPN host")
    return uri


def validate_suite(suite: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9.+-]{0,63}", suite):
        raise ValueError("suite must be a safe Debian codename")
    return suite


def validate_keyring(keyring: str) -> str:
    if not re.fullmatch(r"/usr/share/keyrings/[A-Za-z0-9._-]+\.gpg", keyring):
        raise ValueError("keyring must be an absolute path under /usr/share/keyrings")
    return keyring


def configure(source: Path, uri: str, suite: str | None = None, keyring: str | None = None) -> None:
    uri = validate_uri(uri)
    contents = source.read_text(encoding="utf-8")
    replacements = {"URIs": uri}
    if suite is not None:
        replacements["Suites"] = validate_suite(suite)
    if keyring is not None:
        replacements["Signed-By"] = validate_keyring(keyring)
    for field, value in replacements.items():
        matches = list(re.finditer(rf"(?m)^{re.escape(field)}:[ \t]*\S+[ \t]*$", contents))
        if len(matches) != 1:
            raise ValueError(f"expected exactly one {field} field in the Aevora Deb822 source")
        match = matches[0]
        contents = contents[:match.start()] + f"{field}: {value}" + contents[match.end():]
    source.write_text(contents, encoding="utf-8")


def main() -> int:
    if len(sys.argv) not in {3, 4, 5}:
        print("Usage: set-aevora-repo-uri.py SOURCE_FILE REPOSITORY_URI [SUITE] [KEYRING]", file=sys.stderr)
        return 2
    try:
        suite = sys.argv[3] if len(sys.argv) >= 4 else None
        keyring = sys.argv[4] if len(sys.argv) >= 5 else None
        configure(Path(sys.argv[1]), sys.argv[2], suite, keyring)
    except (OSError, ValueError) as error:
        print(f"[set-aevora-repo-uri] ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
