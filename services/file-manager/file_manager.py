#!/usr/bin/env python3
"""Safe local file manager service for Aevora Files."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from services.common.http_security import JSONRequestHandler, RequestError


DEFAULT_ROOT_NAMES = ("apps", "services", "server", "database", "docs", "scripts", "branding", "iso", "tests")
USER_ROOT_NAMES = ("Documents", "Downloads", "Pictures", "Music", "Videos", "Desktop")


def configured_roots() -> dict[str, Path]:
    configured = os.environ.get("AEVORA_FILE_ROOTS", "").strip()
    if configured:
        values = [Path(value).expanduser() for value in configured.split(os.pathsep) if value.strip()]
        return {path.name or f"root-{index}": path.resolve() for index, path in enumerate(values)}
    user_home = Path("/home/aevora")
    if user_home.is_dir():
        return {
            name: user_home / name
            for name in USER_ROOT_NAMES
            if (user_home / name).is_dir()
        }
    return {
        name: (PROJECT_ROOT / name).resolve()
        for name in DEFAULT_ROOT_NAMES
        if (PROJECT_ROOT / name).exists()
    }


class SafeFileManager:
    def __init__(self, roots: dict[str, Path] | None = None):
        self.roots = roots or configured_roots()

    def _root(self, name: str) -> Path:
        if name not in self.roots:
            raise ValueError("Unknown development root")
        return self.roots[name]

    def resolve(self, root_name: str, relative_path: str = "", allow_root: bool = True) -> Path:
        root = self._root(root_name)
        candidate = (root / relative_path).resolve()
        if not candidate.is_relative_to(root):
            raise ValueError("Path is outside the configured development root")
        if not allow_root and candidate == root:
            raise ValueError("The configured development root cannot be modified")
        return candidate

    def list(self, root_name: str, relative_path: str = "", query: str = "", sort: str = "name", descending: bool = False) -> dict:
        folder = self.resolve(root_name, relative_path)
        if not folder.is_dir():
            raise ValueError("Path is not a directory")
        entries = []
        for entry in folder.iterdir():
            try:
                if entry.is_symlink():
                    continue
                resolved = entry.resolve()
                if not resolved.is_relative_to(self._root(root_name)):
                    continue
                stat = entry.stat()
            except OSError:
                continue
            if query and query.lower() not in entry.name.lower():
                continue
            entries.append({
                "name": entry.name,
                "path": entry.relative_to(self._root(root_name)).as_posix(),
                "isDirectory": entry.is_dir(),
                "size": stat.st_size if entry.is_file() else None,
                "modified": stat.st_mtime,
                "extension": entry.suffix.lower(),
            })
        key = {
            "name": lambda item: item["name"].lower(),
            "size": lambda item: item["size"] or 0,
            "modified": lambda item: item["modified"],
            "type": lambda item: (not item["isDirectory"], item["extension"]),
        }.get(sort, lambda item: item["name"].lower())
        entries.sort(key=key, reverse=descending)
        return {"root": root_name, "path": relative_path.strip("/"), "entries": entries}

    def action(self, payload: dict) -> dict:
        action = payload.get("action")
        root_name = payload.get("root", "")
        if action == "create-folder":
            name = str(payload.get("name", "")).strip()
            if not name or Path(name).name != name:
                raise ValueError("Folder name must be a single safe path segment")
            parent = self.resolve(root_name, payload.get("path", ""))
            destination = self.resolve(root_name, str(parent.relative_to(self._root(root_name)) / name), allow_root=False)
            destination.mkdir()
            return {"ok": True, "path": destination.relative_to(self._root(root_name)).as_posix()}
        if action == "rename":
            source = self.resolve(root_name, payload.get("path", ""), allow_root=False)
            if source.is_symlink():
                raise ValueError("Symbolic links cannot be renamed through Aevora Files")
            name = str(payload.get("name", "")).strip()
            if not name or Path(name).name != name:
                raise ValueError("New name must be a single safe path segment")
            destination = source.parent / name
            if not destination.resolve().is_relative_to(self._root(root_name)):
                raise ValueError("Destination is outside the configured development root")
            source.rename(destination)
            return {"ok": True}
        if action in {"copy", "move"}:
            source = self.resolve(root_name, payload.get("path", ""), allow_root=False)
            if source.is_symlink():
                raise ValueError("Symbolic links cannot be copied or moved through Aevora Files")
            destination_dir = self.resolve(root_name, payload.get("destination", ""))
            if not destination_dir.is_dir():
                raise ValueError("Destination must be an existing directory")
            destination = (destination_dir / source.name).resolve()
            if not destination.is_relative_to(self._root(root_name)):
                raise ValueError("Destination is outside the configured development root")
            if action == "copy":
                shutil.copytree(source, destination) if source.is_dir() else shutil.copy2(source, destination)
            else:
                shutil.move(str(source), str(destination))
            return {"ok": True}
        if action == "delete":
            source = self.resolve(root_name, payload.get("path", ""), allow_root=False)
            if source.is_symlink():
                raise ValueError("Symbolic links cannot be deleted through Aevora Files")
            if source.is_dir():
                shutil.rmtree(source)
            else:
                source.unlink()
            return {"ok": True}
        if action == "properties":
            source = self.resolve(root_name, payload.get("path", ""), allow_root=False)
            stat = source.stat()
            return {
                "name": source.name,
                "path": source.relative_to(self._root(root_name)).as_posix(),
                "isDirectory": source.is_dir(),
                "size": stat.st_size,
                "modified": stat.st_mtime,
                "extension": source.suffix.lower(),
            }
        raise ValueError("Unsupported file action")


class FileManagerHandler(JSONRequestHandler):
    manager: SafeFileManager
    allowed_methods = "GET, POST, OPTIONS"

    def do_GET(self) -> None:
        if not self._origin_is_allowed():
            return
        parsed = urlparse(self.path)
        values = parse_qs(parsed.query, keep_blank_values=True)
        unexpected = set(values) - {"root", "path", "q", "sort", "order"}
        if unexpected:
            parameter = sorted(unexpected)[0]
            self.send_json(400, {"error": "invalid_query", "message": f"Unsupported query parameter: {parameter}"})
            return
        sort = values.get("sort", ["name"])[0]
        order = values.get("order", ["asc"])[0]
        if sort not in {"name", "size", "modified", "type"}:
            self.send_json(400, {"error": "invalid_query", "message": "sort must be one of: name, size, modified, type"})
            return
        if order not in {"asc", "desc"}:
            self.send_json(400, {"error": "invalid_query", "message": "order must be asc or desc"})
            return
        try:
            if parsed.path == "/health":
                self.send_json(200, {"status": "ok"})
            elif parsed.path == "/roots":
                self.send_json(200, {"roots": [{"name": name} for name in self.manager.roots]})
            elif parsed.path == "/list":
                self.send_json(200, self.manager.list(
                    values.get("root", [""])[0],
                    values.get("path", [""])[0],
                    values.get("q", [""])[0],
                    sort,
                    order == "desc",
                ))
            elif parsed.path == "/properties":
                self.send_json(200, self.manager.action({
                    "action": "properties",
                    "root": values.get("root", [""])[0],
                    "path": values.get("path", [""])[0],
                }))
            else:
                self.send_json(404, {"error": "not_found"})
        except (OSError, ValueError) as error:
            self.send_json(400, {"error": "file_operation_failed", "message": str(error)})

    def do_POST(self) -> None:
        if not self._origin_is_allowed():
            return
        if urlparse(self.path).path != "/action":
            self.send_json(404, {"error": "not_found"})
            return
        try:
            self.send_json(200, self.manager.action(self.read_json_body()))
        except RequestError as error:
            self.send_request_error(error)
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
            self.send_json(400, {"error": "file_operation_failed", "message": str(error)})

    def log_message(self, format: str, *args: object) -> None:
        print(f"[file-manager] {format % args}")


def main() -> None:
    port = int(os.environ.get("AEVORA_FILE_PORT", "5070"))
    manager = SafeFileManager()
    handler = type("ConfiguredFileManagerHandler", (FileManagerHandler,), {"manager": manager})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    print(f"[file-manager] serving configured development roots on http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()