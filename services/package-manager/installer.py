#!/usr/bin/env python3
"""Safe package metadata and native package-management boundary."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from services.common.http_security import JSONRequestHandler, RequestError


CATALOG_PATH = Path(os.environ.get("AEVORA_PACKAGE_CATALOG", PROJECT_ROOT / "apps" / "packages" / "catalog.json"))
SUPPORTED_ARCHITECTURES = {"amd64", "arm64"}
PACKAGE_ID = re.compile(r"^[a-z0-9][a-z0-9+.-]{0,63}$")
APT_PACKAGE = re.compile(r"^[a-z0-9][a-z0-9+.-]{0,127}$")
PACKAGE_HELPER = "/usr/local/libexec/aevora-package-helper"
PKEXEC = "/usr/bin/pkexec"
DPKG_QUERY = "/usr/bin/dpkg-query"
APT_CACHE = "/usr/bin/apt-cache"
AEVORA_KEYRING = Path("/usr/share/keyrings/aevora-archive-keyring.gpg")


def tree_checksum(source: Path) -> str:
    digest = hashlib.sha256()
    if source.is_file():
        digest.update(source.read_bytes())
        return digest.hexdigest()
    for path in sorted(item for item in source.rglob("*") if item.is_file()):
        digest.update(path.relative_to(source).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def load_catalog() -> list[dict]:
    payload = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("packages"), list):
        raise ValueError("Package catalog must contain a packages array")
    return [item for item in payload["packages"] if isinstance(item, dict)]


def validate_manifest(manifest: dict, architecture: str) -> None:
    required = (
        "id", "name", "description", "source", "type", "aptPackage", "installable",
        "removable", "version", "developer", "category", "icon", "architecture", "packageUrl",
    )
    missing = [key for key in required if key not in manifest or manifest[key] is None or manifest[key] == ""]
    if missing:
        raise ValueError(f"Package manifest is missing: {', '.join(missing)}")
    if architecture not in SUPPORTED_ARCHITECTURES:
        raise ValueError(f"Unsupported architecture: {architecture}")
    if not isinstance(manifest["id"], str) or not PACKAGE_ID.fullmatch(manifest["id"]):
        raise ValueError("Package manifest contains an invalid package ID")
    if not isinstance(manifest["architecture"], list) or not all(
        isinstance(item, str) and item in SUPPORTED_ARCHITECTURES for item in manifest["architecture"]
    ):
        raise ValueError("Package manifest contains invalid architecture data")
    if architecture not in manifest["architecture"]:
        raise ValueError(f"Package does not support {architecture}")
    if manifest["source"] not in {"debian", "aevora"} or manifest["type"] != "apt":
        raise ValueError("Package source must be Debian or Aevora APT")
    if not isinstance(manifest["packageUrl"], str) or manifest["packageUrl"] != f"apt://{manifest['aptPackage']}":
        raise ValueError("Package source must match its approved APT package")
    if not isinstance(manifest["aptPackage"], str) or not APT_PACKAGE.fullmatch(manifest["aptPackage"]):
        raise ValueError("APT packages must declare a safe aptPackage name")
    if not isinstance(manifest["installable"], bool) or not isinstance(manifest["removable"], bool):
        raise ValueError("Package install and removal flags must be boolean")
    if manifest.get("checksum") is not None and (
        not isinstance(manifest["checksum"], str) or not re.fullmatch(r"[0-9a-fA-F]{64}", manifest["checksum"])
    ):
        raise ValueError("Package checksum must be a SHA-256 value")


def validate_package_id(package_id: object) -> str:
    if not isinstance(package_id, str) or not PACKAGE_ID.fullmatch(package_id):
        raise ValueError("Package ID is invalid")
    return package_id


def development_mode() -> bool:
    return os.environ.get("AEVORA_PACKAGE_MODE", "development") != "native"


def package_state(manifest: dict) -> dict:
    if development_mode():
        return {
            "state": "Development Mode",
            "installed": False,
            "updateAvailable": False,
            "installedVersion": None,
            "candidateVersion": None,
        }
    apt_package = manifest["aptPackage"]
    installed_version = None
    candidate_version = None
    try:
        installed = subprocess.run(
            [DPKG_QUERY, "-W", "-f=${db:Status-Abbrev}\\t${Version}", apt_package],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
            stdin=subprocess.DEVNULL,
        )
        if installed.returncode == 0:
            status, _, version = installed.stdout.strip().partition("\t")
            if status.startswith("ii"):
                installed_version = version or None
        policy = subprocess.run(
            [APT_CACHE, "policy", apt_package],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
            stdin=subprocess.DEVNULL,
        )
        for line in policy.stdout.splitlines():
            if line.strip().startswith("Candidate:"):
                value = line.split(":", 1)[1].strip()
                candidate_version = None if value == "(none)" else value
                break
    except (OSError, subprocess.TimeoutExpired):
        pass
    update_available = bool(
        installed_version and candidate_version and installed_version != candidate_version
    )
    return {
        "state": "Update Available" if update_available else ("Installed" if installed_version else "Not Installed"),
        "installed": installed_version is not None,
        "updateAvailable": update_available,
        "installedVersion": installed_version,
        "candidateVersion": candidate_version,
    }


def catalog_with_state(architecture: str = "amd64") -> list[dict]:
    packages = []
    for manifest in load_catalog():
        validate_manifest(manifest, architecture)
        packages.append({**manifest, **package_state(manifest)})
    return packages


def install_package(package_id: str, architecture: str = "amd64") -> dict:
    package_id = validate_package_id(package_id)
    manifest = next((item for item in load_catalog() if item["id"] == package_id), None)
    if not manifest:
        raise ValueError("Unknown package")
    validate_manifest(manifest, architecture)
    if os.environ.get("AEVORA_DEVELOPMENT_MODE", "0") == "1":
        raise RuntimeError("Development Mode: Native package installation is available inside Aevora OS.")
    if development_mode():
        raise RuntimeError("Development Mode: Native package installation is available inside Aevora OS.")
    if not manifest["installable"]:
        raise RuntimeError("This package is not installable from App Center.")
    return native_operation("install", manifest)


def native_operation(operation: str, manifest: dict) -> dict:
    if operation not in {"install", "remove", "update"}:
        raise ValueError("Unsupported package operation")
    if not Path(PACKAGE_HELPER).is_file() or not Path(PKEXEC).is_file():
        raise RuntimeError("Native package installation requires the PolicyKit package helper.")
    if operation == "remove" and not manifest["removable"]:
        raise RuntimeError("This required system package cannot be removed from App Center.")
    package_id = validate_package_id(manifest["id"])
    try:
        result = subprocess.run(
            [PKEXEC, PACKAGE_HELPER, operation, package_id],
            check=False,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
        )
    except OSError as error:
        raise RuntimeError("The package operation was unavailable.") from error
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "APT rejected the package operation.").strip()
        raise RuntimeError(detail[:400])
    return {"status": f"{operation}_complete", "package": package_id, **package_state(manifest)}


def package_manifest(package_id: object, architecture: str = "amd64") -> dict:
    package_id = validate_package_id(package_id)
    manifest = next((item for item in load_catalog() if item.get("id") == package_id), None)
    if not manifest:
        raise ValueError("Unknown package")
    validate_manifest(manifest, architecture)
    return manifest


class PackageHandler(JSONRequestHandler):
    allowed_methods = "GET, POST, OPTIONS"

    def do_GET(self) -> None:
        if not self._origin_is_allowed():
            return
        parsed = urlparse(self.path)
        values = parse_qs(parsed.query, keep_blank_values=True)
        if values:
            parameter = sorted(values)[0]
            self.send_json(400, {"error": "invalid_query", "message": f"Unsupported query parameter: {parameter}"})
            return
        if parsed.path == "/packages":
            architecture = os.environ.get("AEVORA_ARCHITECTURE", "amd64")
            self.send_json(200, {
                "packages": catalog_with_state(architecture),
                "architectures": sorted(SUPPORTED_ARCHITECTURES),
                "mode": "development" if development_mode() else "native",
                "message": (
                    "Development Mode — Native package installation is available inside Aevora OS."
                    if development_mode() else "Native APT package management is available."
                ),
                "aevoraKeyring": AEVORA_KEYRING.is_file(),
            })
        else:
            self.send_json(404, {"error": "not_found"})

    def do_POST(self) -> None:
        if not self._origin_is_allowed():
            return
        route = urlparse(self.path).path
        if route not in {"/install", "/remove", "/update"}:
            self.send_json(404, {"error": "not_found"})
            return
        try:
            payload = self.read_json_body({"id", "architecture"})
            manifest = package_manifest(payload.get("id"), payload.get("architecture", "amd64"))
            operation = route[1:]
            if operation == "install":
                result = install_package(manifest["id"], payload.get("architecture", "amd64"))
            elif development_mode():
                raise RuntimeError("Development Mode: Native package installation is available inside Aevora OS.")
            else:
                result = native_operation(operation, manifest)
            self.send_json(200, result)
        except RequestError as error:
            self.send_request_error(error)
        except RuntimeError as error:
            self.send_json(409, {"error": "package_install_unavailable", "message": str(error)})
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
            self.send_json(400, {"error": "install_failed", "message": str(error)})


def main() -> None:
    port = int(os.environ.get("AEVORA_PACKAGE_PORT", "5080"))
    handler = PackageHandler
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    print(f"[package-manager] native package boundary on http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()