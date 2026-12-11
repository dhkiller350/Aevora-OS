#!/usr/bin/env python3
"""Local gateway for the optional Aevora Raspberry Pi server.

The Pi is an Aevora metadata/repository server only. This service never
proxies ordinary web traffic and never accepts SSH credentials.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from services.common.http_security import JSONRequestHandler


DEFAULT_CONFIG_DB = PROJECT_ROOT / "database" / "aevora-config.db"
DEFAULT_SERVER_URL = "http://10.0.0.7:8080"
DEFAULT_PORT = 5090
ROUTES = {
    "/health": "/health",
    "/apps": "/apps/index.json",
    "/updates": "/updates/stable.json",
    "/repo": "/repo/",
    "/iso": "/iso/",
}
MAX_RESPONSE_BYTES = 2_000_000


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def configured_server_url() -> str:
    """Read the validated central setting, with a safe local default."""
    fallback = os.environ.get("AEVORA_SERVER_URL", DEFAULT_SERVER_URL).rstrip("/")
    database = Path(os.environ.get("AEVORA_CONFIG_DB", DEFAULT_CONFIG_DB))
    try:
        with sqlite3.connect(database) as connection:
            row = connection.execute(
                "SELECT value FROM settings WHERE key = ?", ("server.base_url",)
            ).fetchone()
        if row:
            value = json.loads(row[0])
            if isinstance(value, str) and value:
                fallback = value.rstrip("/")
    except (OSError, sqlite3.Error, TypeError, ValueError, json.JSONDecodeError):
        pass
    parsed = urlparse(fallback)
    if (
        parsed.scheme != "http"
        or parsed.hostname != "10.0.0.7"
        or parsed.port != 8080
        or parsed.username
        or parsed.password
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        return DEFAULT_SERVER_URL
    return "http://10.0.0.7:8080"


def server_url(route: str) -> str:
    return f"{configured_server_url()}{ROUTES[route]}"


def fetch_server(route: str, timeout: float = 2.5) -> tuple[int, str, str]:
    target = server_url(route)
    request = Request(target, headers={"Accept": "application/json, text/plain"})
    opener = build_opener(NoRedirect)
    try:
        with opener.open(request, timeout=timeout) as response:
            if response.geturl() != target:
                raise ConnectionError("The Aevora server returned an unexpected redirect.")
            content_length = response.headers.get("Content-Length")
            if content_length and (not content_length.isdigit() or int(content_length) > MAX_RESPONSE_BYTES):
                raise ConnectionError("The Aevora server response is too large.")
            return response.status, response.headers.get("Content-Type", ""), response.read(MAX_RESPONSE_BYTES).decode("utf-8", "replace")
    except HTTPError as error:
        return error.code, error.headers.get("Content-Type", ""), error.read(MAX_RESPONSE_BYTES).decode("utf-8", "replace")
    except (OSError, URLError, TimeoutError) as error:
        raise ConnectionError(str(error)) from error


def server_status() -> dict:
    base_url = configured_server_url()
    try:
        status, _, payload = fetch_server("/health")
        online = 200 <= status < 300
        detail = json.loads(payload) if payload else {}
        return {
            "configured": True,
            "online": online,
            "baseUrl": base_url,
            "healthStatus": status,
            "health": detail if isinstance(detail, dict) else {"body": detail},
            "endpoints": {name: f"{base_url}{path}" for name, path in ROUTES.items()},
        }
    except (ConnectionError, OSError, ValueError, json.JSONDecodeError) as error:
        return {
            "configured": True,
            "online": False,
            "baseUrl": base_url,
            "healthStatus": None,
            "message": str(error),
            "endpoints": {name: f"{base_url}{path}" for name, path in ROUTES.items()},
        }


class ServerGatewayHandler(JSONRequestHandler):
    allowed_methods = "GET, OPTIONS"

    def do_GET(self) -> None:
        if not self._origin_is_allowed():
            return
        parsed = urlparse(self.path)
        if parsed.query:
            self.send_json(400, {"error": "invalid_query", "message": "Gateway endpoints do not accept query parameters."})
            return
        route = parsed.path
        if route == "/status":
            self.send_json(200, server_status())
            return
        if route not in ROUTES:
            self.send_json(404, {"error": "not_found"})
            return
        try:
            status, content_type, payload = fetch_server(route)
        except ConnectionError as error:
            self.send_json(503, {"error": "server_offline", "message": str(error)})
            return
        if "application/json" in content_type:
            try:
                parsed = json.loads(payload)
            except json.JSONDecodeError:
                parsed = {"body": payload}
            self.send_json(status, parsed if isinstance(parsed, dict) else {"data": parsed})
            return
        self.send_json(status, {"status": status, "contentType": content_type, "body": payload})

    def log_message(self, format: str, *args: object) -> None:
        print(f"[aevora-server] {format % args}")


def main() -> None:
    port = int(os.environ.get("AEVORA_SERVER_GATEWAY_PORT", str(DEFAULT_PORT)))
    server = ThreadingHTTPServer(("127.0.0.1", port), ServerGatewayHandler)
    print(f"[aevora-server] local gateway on http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()