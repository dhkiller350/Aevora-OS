#!/usr/bin/env python3
"""Local SQLite FTS5 indexer and HTTP service for Aevora Search.

The index is intentionally built only from files and registry entries that
exist on disk. There is no demo or placeholder result path.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlparse


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from services.common.http_security import JSONRequestHandler, RequestError


DEFAULT_DB_PATH = PROJECT_ROOT / "database" / "search.db"
IGNORED_DIRECTORIES = {
    ".git",
    ".local",
    ".agents",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
}
PROJECT_SCAN_ROOTS = ("apps", "services", "server", "database", "docs", "scripts", "branding", "iso")
TEXT_EXTENSIONS = {
    ".css",
    ".cs",
    ".html",
    ".js",
    ".json",
    ".md",
    ".py",
    ".sh",
    ".sql",
    ".toml",
    ".ts",
    ".tsx",
    ".txt",
    ".yaml",
    ".yml",
}


def read_text(path: Path, limit: int = 12000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")[:limit]
    except OSError:
        return ""


def classify_file(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".sh", ".py"} and ("scripts" in path.parts or "services" in path.parts):
        return "command"
    if suffix in {".toml", ".yaml", ".yml", ".ini", ".conf"} or "settings" in path.name.lower():
        return "setting"
    return "file"


def configured_paths(environment_key: str, defaults: list[Path]) -> list[Path]:
    configured = os.environ.get(environment_key, "").strip()
    if not configured:
        return defaults
    return [Path(value).expanduser() for value in configured.split(os.pathsep) if value.strip()]


def parse_desktop_entry(path: Path) -> dict[str, str] | None:
    """Read the searchable fields from a Linux .desktop application file."""
    fields: dict[str, str] = {}
    in_desktop_entry = False
    for raw_line in read_text(path, limit=20000).splitlines():
        line = raw_line.strip()
        if line == "[Desktop Entry]":
            in_desktop_entry = True
            continue
        if line.startswith("[") and line.endswith("]"):
            in_desktop_entry = False
        if not in_desktop_entry or "=" not in line or line.startswith("#"):
            continue
        key, value = line.split("=", 1)
        fields[key] = value.strip()
    if not fields.get("Name") or fields.get("NoDisplay", "").lower() == "true":
        return None
    description = fields.get("Comment") or fields.get("GenericName") or "Installed Linux application"
    keywords = " ".join(
        part for part in (
            fields.get("Keywords", "").replace(";", " "),
            fields.get("Exec", ""),
            fields.get("GenericName", ""),
            fields.get("Categories", "").replace(";", " "),
        ) if part
    )
    return {
        "id": f"application-file:{path}",
        "title": fields["Name"],
        "description": description,
        "path": str(path),
        "type": "application",
        "keywords": keywords,
    }


class SearchIndex:
    def __init__(
        self,
        db_path: Path = DEFAULT_DB_PATH,
        project_root: Path = PROJECT_ROOT,
        scan_roots: list[Path] | None = None,
        application_dirs: list[Path] | None = None,
    ):
        self.db_path = Path(db_path)
        self.project_root = Path(project_root)
        self.scan_roots = scan_roots or configured_paths(
            "AEVORA_SCAN_DIRS",
            [self.project_root / name for name in PROJECT_SCAN_ROOTS],
        )
        self.application_dirs = application_dirs or configured_paths(
            "AEVORA_APPLICATION_DIRS",
            [Path("/usr/share/applications"), Path("~/.local/share/applications").expanduser()],
        )
        self._lock = Lock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with closing(self._connect()) as connection:
            with connection:
                try:
                    existing = {
                        row[1]
                        for row in connection.execute("PRAGMA table_info(search_index)").fetchall()
                    }
                    required = {"id", "title", "description", "path", "type", "keywords"}
                    if existing and existing != required:
                        # The index is derived data and can be safely rebuilt when
                        # the schema evolves.
                        connection.execute("DROP TABLE search_index")
                    connection.execute(
                        """
                        CREATE VIRTUAL TABLE IF NOT EXISTS search_index USING fts5(
                            id UNINDEXED,
                            title,
                            description,
                            path UNINDEXED,
                            type UNINDEXED,
                            keywords
                        )
                        """
                    )
                except sqlite3.OperationalError as error:
                    raise RuntimeError("SQLite FTS5 is required for Aevora Search") from error

    def _add(self, connection: sqlite3.Connection, item: dict[str, str]) -> None:
        connection.execute(
            "INSERT INTO search_index (id, title, description, path, type, keywords) VALUES (?, ?, ?, ?, ?, ?)",
            (
                item["id"],
                item["title"],
                item["description"],
                item.get("path", ""),
                item["type"],
                item.get("keywords", ""),
            ),
        )

    def rebuild(self) -> int:
        with self._lock, closing(self._connect()) as connection:
            with connection:
                connection.execute("DELETE FROM search_index")
                count = 0

                registry_path = self.project_root / "apps" / "registry.json"
                if registry_path.exists():
                    registry = json.loads(read_text(registry_path) or "{}")
                    for app in registry.get("apps", []):
                        if not all(app.get(field) for field in ("id", "name", "description", "category", "entryPoint", "version")):
                            continue
                        self._add(
                            connection,
                            {
                                "id": f"application:{app['id']}",
                                "title": app["name"],
                                "description": app["description"],
                                "path": app["entryPoint"],
                                "type": "application",
                                "keywords": f"{app['category']} {app['version']} {app.get('icon', '')}",
                            },
                        )
                        count += 1

                for application_dir in self.application_dirs:
                    if not application_dir.exists():
                        continue
                    print(
                        f"[search-indexer] scanning desktop entries in {application_dir}",
                        flush=True,
                    )
                    for path in sorted(application_dir.glob("*.desktop")):
                        item = parse_desktop_entry(path)
                        if item:
                            self._add(connection, item)
                            count += 1

                for root in self.scan_roots:
                    if not root.exists():
                        continue
                    print(f"[search-indexer] scanning files in {root}", flush=True)
                    for path in root.rglob("*"):
                        if not path.is_file() or path.suffix.lower() not in TEXT_EXTENSIONS:
                            continue
                        if any(part in IGNORED_DIRECTORIES for part in path.parts):
                            continue
                        try:
                            relative_path = path.relative_to(self.project_root)
                        except ValueError:
                            relative_path = Path(path.name)
                        content = read_text(path)
                        if not content:
                            continue
                        item_type = classify_file(path)
                        display_path = (
                            relative_path.as_posix()
                            if path.is_relative_to(self.project_root)
                            else str(path)
                        )
                        self._add(
                            connection,
                            {
                                "id": f"{item_type}:{path}",
                                "title": path.name,
                                "description": f"Local {item_type} in {path.parent}",
                                "path": display_path,
                                "type": item_type,
                                "keywords": content,
                            },
                        )
                        count += 1
                return count

    def search(self, query: str, item_type: str = "", limit: int = 40) -> list[dict[str, str]]:
        normalized = query.strip()
        if not normalized:
            return []
        tokens = re.findall(r"[A-Za-z0-9_./-]+", normalized)
        if not tokens:
            return []
        match_query = " ".join(f'"{token.replace(chr(34), "")}"*' for token in tokens)
        safe_limit = max(1, min(limit, 100))
        sql = """
            SELECT id, title, description, path, type
            FROM search_index
            WHERE search_index MATCH ?
        """
        parameters: list[object] = [match_query]
        if item_type:
            sql += " AND type = ?"
            parameters.append(item_type)
        sql += " ORDER BY bm25(search_index), title LIMIT ?"
        parameters.append(safe_limit)
        with closing(self._connect()) as connection:
            rows = connection.execute(sql, parameters).fetchall()
        results = []
        for row in rows:
            item = {**dict(row), "category": row["type"]}
            item["action"] = self.action_for(item)
            results.append(item)
        return results

    @staticmethod
    def action_for(item: dict[str, str]) -> dict[str, str]:
        if item["type"] == "application" and item["id"].startswith("application:"):
            return {"type": "launch-app", "appId": item["id"].split(":", 1)[1]}
        if item["type"] == "application" and item["id"].startswith("application-file:"):
            return {"type": "launch-desktop", "resultId": item["id"]}
        if item["type"] == "setting":
            return {"type": "open-settings", "category": "Settings"}
        if item["type"] == "file":
            return {"type": "open-file", "path": item["path"]}
        if item["type"] == "command":
            return {"type": "open-command", "path": item["path"]}
        return {"type": "none"}

    def launch_desktop(self, result_id: object) -> dict[str, str]:
        if not isinstance(result_id, str) or not result_id.startswith("application-file:"):
            raise ValueError("Only indexed desktop entries can be launched")
        path = Path(result_id.split(":", 1)[1]).resolve()
        allowed = [directory.resolve() for directory in self.application_dirs]
        if not any(path.is_relative_to(directory) for directory in allowed):
            raise ValueError("Desktop entry is outside approved application directories")
        launcher = shutil.which("gtk-launch")
        if not launcher:
            raise RuntimeError("gtk-launch is unavailable")
        result = subprocess.run([launcher, path.stem], check=False, capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
        if result.returncode != 0:
            raise RuntimeError("The desktop entry could not be launched")
        return {"status": "launched", "desktop": path.stem}


class SearchRequestHandler(JSONRequestHandler):
    index: SearchIndex
    allowed_methods = "GET, POST, OPTIONS"

    def do_GET(self) -> None:
        if not self._origin_is_allowed():
            return
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            self.send_json(200, {"status": "ok"})
            return
        if parsed.path not in {"/search", "/api/search"}:
            self.send_json(404, {"error": "not_found"})
            return
        values = parse_qs(parsed.query, keep_blank_values=True)
        unexpected = set(values) - {"q", "type", "category", "limit"}
        if unexpected:
            parameter = sorted(unexpected)[0]
            self.send_json(400, {"error": "invalid_query", "message": f"Unsupported query parameter: {parameter}"})
            return
        query = values.get("q", [""])[0]
        item_type = values.get("type", values.get("category", [""]))[0]
        try:
            limit = int(values.get("limit", ["40"])[0])
        except ValueError:
            self.send_json(400, {"error": "invalid_query", "message": "limit must be an integer"})
            return
        self.send_json(200, {"query": query, "type": item_type, "results": self.index.search(query, item_type, limit)})

    def do_POST(self) -> None:
        if not self._origin_is_allowed():
            return
        route = urlparse(self.path).path
        if route == "/action":
            try:
                payload = self.read_json_body({"resultId"})
                self.send_json(200, self.index.launch_desktop(payload.get("resultId")))
            except RequestError as error:
                self.send_request_error(error)
            except (OSError, RuntimeError, ValueError) as error:
                self.send_json(400, {"error": "action_failed", "message": str(error)})
            return
        if route != "/reindex":
            self.send_json(404, {"error": "not_found"})
            return
        try:
            count = self.index.rebuild()
            self.send_json(200, {"indexed": count})
        except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as error:
            self.send_json(500, {"error": "reindex_failed", "message": str(error)})

    def log_message(self, format: str, *args: object) -> None:
        print(f"[search-indexer] {format % args}")


def main() -> None:
    db_path = Path(os.environ.get("AEVORA_SEARCH_DB", DEFAULT_DB_PATH))
    port = int(os.environ.get("AEVORA_SEARCH_PORT", "5050"))
    configured_roots = os.environ.get("AEVORA_SCAN_DIRS", "<project defaults>")
    print(
        f"[search-indexer] startup: database={db_path}; scan_roots={configured_roots}",
        flush=True,
    )
    try:
        index = SearchIndex(db_path=db_path)
        indexed = index.rebuild()
    except Exception as error:
        print(f"[search-indexer] startup failed: {error}", file=sys.stderr, flush=True)
        raise
    handler = type("ConfiguredSearchRequestHandler", (SearchRequestHandler,), {"index": index})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    print(
        f"[search-indexer] ready: indexed {indexed} local records on "
        f"http://127.0.0.1:{port}",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()