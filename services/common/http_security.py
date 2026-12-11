"""Shared security and JSON HTTP helpers for Aevora localhost services."""

from __future__ import annotations

import json
import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from typing import Any


MAX_BODY_BYTES = 128 * 1024
DEFAULT_ALLOWED_ORIGINS = {
    "http://127.0.0.1:4173",
    "http://localhost:4173",
    "http://127.0.0.1:80",
    "http://localhost",
}


class RequestError(ValueError):
    """A safe client-facing request validation error."""

    def __init__(self, code: str, message: str, status: int = HTTPStatus.BAD_REQUEST):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def allowed_origins() -> set[str]:
    configured = os.environ.get("AEVORA_ALLOWED_ORIGINS", "").strip()
    if not configured:
        return set(DEFAULT_ALLOWED_ORIGINS)
    return {origin.strip() for origin in configured.split(",") if origin.strip()}


def origin_is_allowed(origin: str | None) -> bool:
    return not origin or origin in allowed_origins()


class JSONRequestHandler(BaseHTTPRequestHandler):
    """Base handler with bounded requests and a JSON error contract."""

    allowed_methods = "GET, POST, OPTIONS"

    def _origin_is_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if origin_is_allowed(origin):
            return True
        self.send_json(
            HTTPStatus.FORBIDDEN,
            {"error": "origin_not_allowed", "message": "This local API does not accept the supplied origin."},
        )
        return False

    def send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, sort_keys=True).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        origin = self.headers.get("Origin")
        if origin and origin_is_allowed(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Methods", self.allowed_methods)
        self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        if code == HTTPStatus.NOT_IMPLEMENTED:
            code = HTTPStatus.METHOD_NOT_ALLOWED
            message = f"Method {self.command} is not allowed"
        self.send_json(
            code,
            {
                "error": HTTPStatus(code).phrase.lower().replace(" ", "_"),
                "message": message or HTTPStatus(code).phrase,
            },
        )

    def do_OPTIONS(self) -> None:  # noqa: N802
        if not self._origin_is_allowed():
            return
        self.send_response(HTTPStatus.NO_CONTENT)
        origin = self.headers.get("Origin")
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Methods", self.allowed_methods)
        self.send_header("Vary", "Origin")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def read_json_body(self, allowed_fields: set[str] | None = None) -> dict[str, Any]:
        content_type = self.headers.get("Content-Type", "")
        if not content_type.lower().split(";", 1)[0].strip() == "application/json":
            raise RequestError("invalid_content_type", "Requests must use Content-Type: application/json.")
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            raise RequestError("missing_content_length", "Content-Length is required.")
        try:
            length = int(raw_length)
        except ValueError as error:
            raise RequestError("invalid_content_length", "Content-Length must be an integer.") from error
        if length < 0 or length > MAX_BODY_BYTES:
            raise RequestError("body_too_large", f"Request bodies must be between 0 and {MAX_BODY_BYTES} bytes.")
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise RequestError("truncated_body", "The request body was truncated.")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise RequestError("invalid_json", "Request body must be valid UTF-8 JSON.") from error
        if not isinstance(payload, dict):
            raise RequestError("invalid_body", "Request body must be a JSON object.")
        if allowed_fields is not None:
            unknown = sorted(set(payload) - allowed_fields)
            if unknown:
                raise RequestError("unknown_field", f"Unsupported request field: {unknown[0]}")
        return payload

    def send_request_error(self, error: RequestError) -> None:
        self.send_json(error.status, {"error": error.code, "message": error.message})