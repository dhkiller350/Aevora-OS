#!/usr/bin/env python3
"""Centralized SQLite-backed configuration service for Aevora OS."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from services.common.http_security import JSONRequestHandler, RequestError


DEFAULT_DB_PATH = PROJECT_ROOT / "database" / "aevora-config.db"
CATEGORIES = (
    "System",
    "Appearance",
    "Network",
    "Bluetooth",
    "Sound",
    "Display",
    "Storage",
    "Apps",
    "Privacy",
    "Security",
    "Updates",
    "Server",
    "About",
)

SETTING_DEFINITIONS = (
    {"key": "system.startup_mode", "category": "System", "label": "Startup mode", "type": "select", "options": ["Normal", "Safe"], "default": "Normal"},
    {"key": "appearance.theme", "category": "Appearance", "label": "Theme", "type": "select", "options": ["dark", "light"], "default": "dark"},
    {"key": "appearance.reduce_motion", "category": "Appearance", "label": "Reduce motion", "type": "boolean", "default": False},
    {"key": "network.metered", "category": "Network", "label": "Treat network as metered", "type": "boolean", "default": False},
    {"key": "bluetooth.enabled", "category": "Bluetooth", "label": "Bluetooth enabled", "type": "boolean", "default": False},
    {"key": "sound.volume", "category": "Sound", "label": "Master volume", "type": "number", "min": 0, "max": 100, "default": 72},
    {"key": "display.scale", "category": "Display", "label": "Display scale", "type": "select", "options": ["100%", "125%", "150%"], "default": "100%"},
    {"key": "storage.auto_mount", "category": "Storage", "label": "Automatically mount removable storage", "type": "boolean", "default": True},
    {"key": "apps.allow_developer_packages", "category": "Apps", "label": "Allow developer packages", "type": "boolean", "default": True},
    {"key": "privacy.telemetry", "category": "Privacy", "label": "Share anonymous diagnostics", "type": "boolean", "default": False},
    {"key": "security.auto_lock", "category": "Security", "label": "Lock when idle", "type": "boolean", "default": True},
    {"key": "updates.channel", "category": "Updates", "label": "Update channel", "type": "select", "options": ["Developer Preview", "Stable"], "default": "Developer Preview"},
    {"key": "server.enabled", "category": "Server", "label": "Use Aevora server services", "type": "boolean", "default": True},
    {"key": "server.base_url", "category": "Server", "label": "Aevora server URL", "type": "text", "default": "http://10.0.0.7:8080"},
    {"key": "about.version", "category": "About", "label": "Version", "type": "readonly", "default": "Aevora OS 1.0"},
)


class ConfigurationStore:
    def __init__(self, db_path: Path = DEFAULT_DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )

    def schema(self) -> dict:
        return {"categories": list(CATEGORIES), "settings": list(SETTING_DEFINITIONS)}

    def get_all(self) -> dict[str, object]:
        values = {
            definition["key"]: definition["default"]
            for definition in SETTING_DEFINITIONS
        }
        with self._connect() as connection:
            rows = connection.execute("SELECT key, value FROM settings").fetchall()
        for row in rows:
            values[row["key"]] = json.loads(row["value"])
        return values

    def set(self, key: str, value: object, category: str) -> object:
        definition = next((item for item in SETTING_DEFINITIONS if item["key"] == key), None)
        if not definition:
            raise ValueError("Unknown setting key")
        if category != definition["category"]:
            raise ValueError("Setting category does not match its schema")
        if definition["type"] == "readonly":
            raise ValueError("This setting is read-only")
        if definition["type"] == "boolean" and not isinstance(value, bool):
            raise ValueError("Boolean setting requires a boolean value")
        if definition["type"] == "number" and (not isinstance(value, (int, float)) or not definition["min"] <= value <= definition["max"]):
            raise ValueError("Number setting is outside its allowed range")
        if definition["type"] == "select" and value not in definition["options"]:
            raise ValueError("Value is not an allowed option")
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO settings (key, category, value, updated_at)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(key) DO UPDATE SET
                    category = excluded.category,
                    value = excluded.value,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (key, category, json.dumps(value)),
            )
        return value


class ConfigurationRequestHandler(JSONRequestHandler):
    store: ConfigurationStore
    allowed_methods = "GET, PUT, OPTIONS"

    def do_GET(self) -> None:
        if not self._origin_is_allowed():
            return
        parsed = urlparse(self.path)
        values = parse_qs(parsed.query, keep_blank_values=True)
        if values:
            parameter = sorted(values)[0]
            self.send_json(400, {"error": "invalid_query", "message": f"Unsupported query parameter: {parameter}"})
            return
        route = parsed.path
        if route == "/health":
            self.send_json(200, {"status": "ok"})
        elif route == "/schema":
            self.send_json(200, self.store.schema())
        elif route == "/settings":
            self.send_json(200, {"settings": self.store.get_all()})
        else:
            self.send_json(404, {"error": "not_found"})

    def do_PUT(self) -> None:
        if not self._origin_is_allowed():
            return
        if urlparse(self.path).path != "/settings":
            self.send_json(404, {"error": "not_found"})
            return
        try:
            payload = self.read_json_body({"key", "value", "category"})
            value = self.store.set(payload["key"], payload["value"], payload["category"])
            self.send_json(200, {"key": payload["key"], "value": value})
        except RequestError as error:
            self.send_request_error(error)
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
            self.send_json(400, {"error": "invalid_setting", "message": str(error)})

    def log_message(self, format: str, *args: object) -> None:
        print(f"[config] {format % args}")


def main() -> None:
    database = Path(os.environ.get("AEVORA_CONFIG_DB", DEFAULT_DB_PATH))
    port = int(os.environ.get("AEVORA_CONFIG_PORT", "5060"))
    store = ConfigurationStore(database)
    handler = type("ConfiguredConfigurationRequestHandler", (ConfigurationRequestHandler,), {"store": store})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    print(f"[config] serving centralized settings on http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()