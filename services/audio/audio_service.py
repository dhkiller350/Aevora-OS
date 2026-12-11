#!/usr/bin/env python3
"""Read and control the current Linux audio session through wpctl or pactl."""

from __future__ import annotations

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


DEFAULT_PORT = 5140


class AudioError(RuntimeError):
    """A safe native audio error."""


def run_audio(command: list[str], timeout: float = 5) -> str:
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise AudioError("The Linux audio command was unavailable or timed out.") from error
    if result.returncode != 0:
        raise AudioError("The audio subsystem rejected the requested operation.")
    return result.stdout


def status() -> dict[str, object]:
    wpctl = shutil.which("wpctl")
    if wpctl:
        output = run_audio([wpctl, "status"])
        return {"native": True, "backend": "pipewire", "available": True, "summary": output[:16000]}
    pactl = shutil.which("pactl")
    if pactl:
        sinks = run_audio([pactl, "list", "short", "sinks"])
        sources = run_audio([pactl, "list", "short", "sources"])
        defaults = run_audio([pactl, "get-default-sink"])
        return {
            "native": True,
            "backend": "pulseaudio",
            "available": True,
            "outputs": sinks.splitlines(),
            "inputs": sources.splitlines(),
            "default_output": defaults.strip(),
        }
    return {"native": True, "available": False, "reason": "PipeWire and PulseAudio controls are unavailable."}


class AudioHandler(JSONRequestHandler):
    allowed_methods = "GET, POST, OPTIONS"

    def do_GET(self) -> None:
        if not self._origin_is_allowed():
            return
        parsed = urlparse(self.path)
        if parse_qs(parsed.query, keep_blank_values=True):
            self.send_json(400, {"error": "invalid_query", "message": "Audio endpoints do not accept query parameters."})
            return
        if parsed.path == "/health":
            self.send_json(200, {"status": "ok", "native": True})
            return
        if parsed.path in {"/status", "/devices"}:
            try:
                self.send_json(200, status())
            except AudioError as error:
                self.send_json(503, {"error": "audio_unavailable", "message": str(error)})
            return
        self.send_json(404, {"error": "not_found"})

    def do_POST(self) -> None:
        if not self._origin_is_allowed():
            return
        if urlparse(self.path).path != "/volume":
            self.send_json(404, {"error": "not_found"})
            return
        try:
            payload = self.read_json_body({"percent", "muted"})
            percent = payload.get("percent")
            muted = payload.get("muted")
            if percent is not None and (not isinstance(percent, (int, float)) or not 0 <= percent <= 100):
                raise RequestError("invalid_volume", "Volume must be between 0 and 100.")
            if muted is not None and not isinstance(muted, bool):
                raise RequestError("invalid_mute", "muted must be boolean.")
            wpctl = shutil.which("wpctl")
            if not wpctl:
                raise AudioError("Volume control requires wpctl on the running system.")
            if percent is not None:
                run_audio([wpctl, "set-volume", "@DEFAULT_AUDIO_SINK@", f"{percent / 100:.2f}"])
            if muted is not None:
                run_audio([wpctl, "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if muted else "0"])
            self.send_json(200, {"status": "updated"})
        except RequestError as error:
            self.send_request_error(error)
        except AudioError as error:
            self.send_json(503, {"error": "audio_operation_failed", "message": str(error)})

    def log_message(self, format: str, *args: object) -> None:
        print(f"[audio] {format % args}")


def main() -> None:
    port = int(os.environ.get("AEVORA_AUDIO_PORT", str(DEFAULT_PORT)))
    server = ThreadingHTTPServer(("127.0.0.1", port), AudioHandler)
    print(f"[audio] native PipeWire/PulseAudio service on http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()