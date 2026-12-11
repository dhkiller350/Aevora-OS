"""Host-side smoke coverage for the local Aevora service contracts."""

from __future__ import annotations

import json
import os
from unittest import mock
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from threading import Thread
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
from xml.etree import ElementTree

from services.installer import installer


PROJECT_ROOT = Path(__file__).parents[1]
SERVICE_STARTUP_TIMEOUT_SECONDS = 60
SERVICE_STARTUP_POLL_INTERVAL_SECONDS = 0.1
LOCAL_URL_OPENER = build_opener(ProxyHandler({}))
SERVICE_PATHS = {
    "search": PROJECT_ROOT / "services" / "search-indexer" / "search_indexer.py",
    "config": PROJECT_ROOT / "services" / "config" / "configuration.py",
    "files": PROJECT_ROOT / "services" / "file-manager" / "file_manager.py",
    "packages": PROJECT_ROOT / "services" / "package-manager" / "installer.py",
    "telemetry": PROJECT_ROOT / "services" / "system-telemetry" / "telemetry.py",
    "network": PROJECT_ROOT / "services" / "network" / "network_service.py",
    "bluetooth": PROJECT_ROOT / "services" / "bluetooth" / "bluetooth_service.py",
    "audio": PROJECT_ROOT / "services" / "audio" / "audio_service.py",
    "installer": PROJECT_ROOT / "services" / "installer" / "installer.py",
}


def add_localhost_proxy_exclusions(environment: dict[str, str]) -> None:
    for variable in ("NO_PROXY", "no_proxy"):
        entries = [entry.strip() for entry in environment.get(variable, "").split(",") if entry.strip()]
        normalized = {entry.lower() for entry in entries}
        for host in ("localhost", "127.0.0.1", "::1"):
            if host not in normalized:
                entries.append(host)
                normalized.add(host)
        environment[variable] = ",".join(entries)


def reserve_port() -> socket.socket:
    reservation = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    reservation.bind(("127.0.0.1", 0))
    return reservation


def get_json(port: int, route: str) -> tuple[int, dict]:
    try:
        with LOCAL_URL_OPENER.open(f"http://127.0.0.1:{port}{route}", timeout=2) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


def get_json_with_origin(port: int, route: str, origin: str) -> tuple[int, dict]:
    request = Request(
        f"http://127.0.0.1:{port}{route}",
        headers={"Origin": origin},
    )
    try:
        with LOCAL_URL_OPENER.open(request, timeout=2) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


def request_json(port: int, route: str, method: str, payload: dict | None = None) -> tuple[int, dict]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(
        f"http://127.0.0.1:{port}{route}",
        data=body,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with LOCAL_URL_OPENER.open(request, timeout=2) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


class LocalServicesSmokeTests(unittest.TestCase):
    def test_all_local_services_start_with_isolated_state(self):
        with tempfile.TemporaryDirectory(prefix="aevora-service-smoke-") as directory:
            state = Path(directory)
            search_root = state / "search-input"
            search_root.mkdir()
            (search_root / "smoke-note.md").write_text(
                "A local smoke-test record for the Search service.",
                encoding="utf-8",
            )
            application_root = state / "applications"
            application_root.mkdir()
            file_root = state / "files"
            file_root.mkdir()
            (file_root / "sample.txt").write_text("isolated file", encoding="utf-8")

            package_catalog = state / "catalog.json"
            package_catalog.write_bytes(
                (PROJECT_ROOT / "apps" / "packages" / "catalog.json").read_bytes()
            )

            port_reservations = {name: reserve_port() for name in SERVICE_PATHS}
            ports = {
                name: int(reservation.getsockname()[1])
                for name, reservation in port_reservations.items()
            }
            environment = os.environ.copy()
            environment.update(
                {
                    "AEVORA_SEARCH_PORT": str(ports["search"]),
                    "AEVORA_SEARCH_DB": str(state / "search.db"),
                    "AEVORA_SCAN_DIRS": str(search_root),
                    "AEVORA_APPLICATION_DIRS": str(application_root),
                    "AEVORA_CONFIG_PORT": str(ports["config"]),
                    "AEVORA_CONFIG_DB": str(state / "configuration.db"),
                    "AEVORA_FILE_PORT": str(ports["files"]),
                    "AEVORA_FILE_ROOTS": str(file_root),
                    "AEVORA_PACKAGE_PORT": str(ports["packages"]),
                    "AEVORA_PACKAGE_CATALOG": str(package_catalog),
                    "AEVORA_PACKAGE_INSTALL_ROOT": str(state / "installed-packages"),
                    "AEVORA_TELEMETRY_PORT": str(ports["telemetry"]),
                    "AEVORA_NETWORK_PORT": str(ports["network"]),
                    "AEVORA_BLUETOOTH_PORT": str(ports["bluetooth"]),
                    "AEVORA_AUDIO_PORT": str(ports["audio"]),
                    "AEVORA_INSTALLER_PORT": str(ports["installer"]),
                    "HTTP_PROXY": "http://127.0.0.1:1",
                    "http_proxy": "http://127.0.0.1:1",
                    "NO_PROXY": "",
                    "no_proxy": "",
                }
            )
            add_localhost_proxy_exclusions(environment)

            processes: list[subprocess.Popen[str]] = []
            service_log_dir = state / "service-logs"
            service_log_dir.mkdir()
            service_logs: dict[str, Path] = {}
            try:
                for name, path in SERVICE_PATHS.items():
                    log_path = service_log_dir / f"{name}.log"
                    service_logs[name] = log_path
                    port_reservations[name].close()
                    with log_path.open("w", encoding="utf-8") as log_file:
                        processes.append(
                            subprocess.Popen(
                                [sys.executable, "-u", str(path)],
                                cwd=PROJECT_ROOT,
                                env=environment,
                                stdout=log_file,
                                stderr=subprocess.STDOUT,
                                text=True,
                            )
                        )

                readiness_checks = (
                    ("search", "/health"),
                    ("config", "/health"),
                    ("files", "/health"),
                    ("packages", "/packages"),
                    ("telemetry", "/telemetry"),
                    ("network", "/health"),
                    ("bluetooth", "/health"),
                    ("audio", "/health"),
                    ("installer", "/health"),
                )
                for process, (name, route) in zip(processes, readiness_checks, strict=True):
                    self._wait_for_service(
                        process,
                        name,
                        ports[name],
                        route,
                        service_logs[name],
                    )

                status, payload = get_json(ports["search"], "/health")
                self.assertEqual((status, payload), (200, {"status": "ok"}))
                status, payload = get_json(ports["search"], "/search?q=smoke")
                self.assertEqual(status, 200)
                self.assertEqual(payload["query"], "smoke")
                self.assertTrue(any(result["path"].endswith("smoke-note.md") for result in payload["results"]))

                status, payload = get_json(ports["config"], "/health")
                self.assertEqual((status, payload), (200, {"status": "ok"}))
                status, payload = get_json(ports["config"], "/schema")
                self.assertEqual(status, 200)
                self.assertIn("settings", payload)
                status, payload = get_json(ports["config"], "/settings")
                self.assertEqual(status, 200)
                self.assertIn("appearance.theme", payload["settings"])

                status, payload = get_json(ports["files"], "/health")
                self.assertEqual((status, payload), (200, {"status": "ok"}))
                status, payload = get_json(ports["files"], "/roots")
                self.assertEqual(status, 200)
                self.assertEqual(len(payload["roots"]), 1)
                root_name = payload["roots"][0]["name"]
                status, payload = get_json(ports["files"], f"/list?root={root_name}")
                self.assertEqual(status, 200)
                self.assertEqual(payload["entries"][0]["name"], "sample.txt")

                status, payload = get_json(ports["packages"], "/packages")
                self.assertEqual(status, 200)
                self.assertEqual(payload["architectures"], ["amd64", "arm64"])
                self.assertTrue(payload["packages"])
                self.assertTrue(all("id" in package for package in payload["packages"]))

                status, payload = get_json(ports["telemetry"], "/telemetry")
                self.assertEqual(status, 200)
                self.assertEqual(payload["status"], "ok")
                self.assertIn("battery", payload)
                self.assertIn("firmware", payload)
                if payload["cpu"].get("available"):
                    self.assertNotEqual(payload["cpu"].get("model"), "0")

                for service_name in ("network", "bluetooth", "audio"):
                    status, payload = get_json(ports[service_name], "/health")
                    self.assertEqual(status, 200)
                    self.assertEqual(payload["status"], "ok")
                    self.assertTrue(payload["native"])

                status, payload = get_json(ports["installer"], "/status")
                self.assertEqual(status, 200)
                self.assertIn("mode", payload)

                for name, port in ports.items():
                    with self.subTest(service=name, request="unknown route"):
                        status, payload = get_json(port, "/does-not-exist")
                        self.assertEqual(status, 404)
                        self.assertEqual(payload, {"error": "not_found"})

                malformed_queries = {
                    "search": ("/search?limit=not-a-number", "invalid_query"),
                    "config": ("/settings?unexpected=value", "invalid_query"),
                    "files": ("/list?sort=unsupported", "invalid_query"),
                    "packages": ("/packages?unexpected=value", "invalid_query"),
                    "telemetry": ("/telemetry?unexpected=value", "invalid_query"),
                    "network": ("/status?unexpected=value", "invalid_query"),
                    "bluetooth": ("/status?unexpected=value", "invalid_query"),
                    "audio": ("/status?unexpected=value", "invalid_query"),
                }
                for name, (route, error_key) in malformed_queries.items():
                    with self.subTest(service=name, request="malformed query"):
                        status, payload = get_json(ports[name], route)
                        self.assertEqual(status, 400)
                        self.assertEqual(set(payload), {"error", "message"})
                        self.assertEqual(payload["error"], error_key)

                for name in ("config", "files", "packages", "telemetry", "network", "bluetooth", "audio", "installer"):
                    with self.subTest(service=name, request="disallowed origin"):
                        status, payload = get_json_with_origin(ports[name], "/health", "http://evil.example")
                        self.assertEqual(status, 403)
                        self.assertEqual(payload["error"], "origin_not_allowed")

                status, payload = request_json(
                    ports["network"],
                    "/wifi/connect",
                    "POST",
                    {"ssid": "office\u0000touch /tmp/pwned", "password": "secret"},
                )
                self.assertEqual(status, 400)
                self.assertEqual(payload["error"], "invalid_ssid")

                status, payload = request_json(ports["network"], "/radio", "POST", {"enabled": "yes"})
                self.assertEqual(status, 400)
                self.assertEqual(payload["error"], "invalid_enabled")

                status, payload = request_json(ports["config"], "/health", "PATCH")
                self.assertEqual(status, 405)
                self.assertEqual(payload["error"], "method_not_allowed")
            finally:
                for reservation in port_reservations.values():
                    reservation.close()
                for process in processes:
                    process.terminate()
                for process in processes:
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)

            self.assertEqual(
                sorted(path.relative_to(state).as_posix() for path in state.rglob("*")),
                sorted(
                    [
                        "applications",
                        "catalog.json",
                        "configuration.db",
                        "files",
                        "files/sample.txt",
                        "search-input",
                        "search-input/smoke-note.md",
                        "service-logs",
                        *(f"service-logs/{name}.log" for name in SERVICE_PATHS),
                        "search.db",
                    ]
                ),
            )

    def _wait_for_service(
        self,
        process: subprocess.Popen[str],
        service_name: str,
        port: int,
        route: str,
        log_path: Path,
    ) -> None:
        deadline = time.monotonic() + SERVICE_STARTUP_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            if process.poll() is not None:
                self.fail(
                    f"{service_name} service exited with status {process.returncode} "
                    f"before {route} became ready.\nStartup log ({log_path}):\n"
                    f"{self._startup_log_tail(log_path)}"
                )
            try:
                status, _ = get_json(port, route)
                if status == 200:
                    return
            except (OSError, URLError, ValueError, json.JSONDecodeError):
                time.sleep(SERVICE_STARTUP_POLL_INTERVAL_SECONDS)
        self.fail(
            f"Timed out after {SERVICE_STARTUP_TIMEOUT_SECONDS} seconds waiting for "
            f"{service_name} at http://127.0.0.1:{port}{route}.\n"
            f"Startup log ({log_path}):\n{self._startup_log_tail(log_path)}"
        )

    @staticmethod
    def _startup_log_tail(log_path: Path) -> str:
        try:
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as error:
            return f"Could not read service log: {error}"
        return "\n".join(lines[-40:]) if lines else "(service produced no startup output)"


class LocalServiceStartupTests(unittest.TestCase):
    def test_localhost_proxy_exclusions_preserve_existing_entries(self):
        environment = {
            "NO_PROXY": "example.internal",
            "no_proxy": "localhost",
        }
        add_localhost_proxy_exclusions(environment)
        self.assertEqual(
            environment["NO_PROXY"],
            "example.internal,localhost,127.0.0.1,::1",
        )
        self.assertEqual(environment["no_proxy"], "localhost,127.0.0.1,::1")

    def test_startup_timeout_reports_service_and_recent_log(self):
        with tempfile.TemporaryDirectory(prefix="aevora-startup-timeout-") as directory:
            log_path = Path(directory) / "search.log"
            log_path.write_text("search index is still warming up\n", encoding="utf-8")
            process = mock.Mock()
            process.poll.return_value = None
            smoke_test = LocalServicesSmokeTests()
            with (
                mock.patch.object(sys.modules[__name__], "SERVICE_STARTUP_TIMEOUT_SECONDS", 0.001),
                mock.patch.object(sys.modules[__name__], "get_json", side_effect=URLError("not ready")),
                mock.patch.object(sys.modules[__name__].time, "sleep", return_value=None),
                self.assertRaises(AssertionError) as raised,
            ):
                smoke_test._wait_for_service(process, "search", 5050, "/health", log_path)
            self.assertIn("search", str(raised.exception))
            self.assertIn("search index is still warming up", str(raised.exception))

    def test_service_startup_window_is_sixty_seconds(self):
        self.assertEqual(SERVICE_STARTUP_TIMEOUT_SECONDS, 60)


class InstallerIntegrationTests(unittest.TestCase):
    def test_image_launchers_use_preview_origin_and_session_launch(self):
        image = PROJECT_ROOT / "iso" / "config" / "includes.chroot"
        for name in ("aevora-installer", "aevora-hardware-test", "aevora-settings"):
            launcher = (image / "usr/share/applications" / f"{name}.desktop").read_text()
            self.assertIn("http://127.0.0.1:4173/apps/", launcher)
            self.assertNotIn("file://", launcher)

        session = (image / "etc/xdg/autostart/aevora-installer-service.desktop").read_text()
        self.assertIn("Exec=/usr/bin/python3 /opt/aevora/services/installer/installer.py", session)
        self.assertFalse((image / "etc/systemd/system/aevora-installer.service").exists())
        hook = (PROJECT_ROOT / "iso/config/hooks/live/9500-aevora-setup.hook.chroot").read_text()
        self.assertNotIn("systemctl enable aevora-installer.service", hook)
        self.assertFalse((image / "etc/lightdm/lightdm.conf.d/50-aevora.conf").exists(),
                         "a locked live account must not be autologged into the installed system")

        policy = ElementTree.parse(image / "usr/share/polkit-1/actions/org.aevora.install.policy")
        action = policy.find("./action")
        self.assertEqual(action.attrib["id"], "org.aevora.install")
        annotations = {node.attrib["key"]: node.text for node in action.findall("annotate")}
        self.assertEqual(annotations["org.freedesktop.policykit.exec.path"],
                         "/usr/local/libexec/aevora-calamares")
        self.assertEqual(annotations["org.freedesktop.policykit.exec.allow_gui"], "true")
        rule = (image / "etc/polkit-1/rules.d/49-aevora-install.rules").read_text()
        for required in ("org.aevora.install", "subject.local", "subject.active",
                         'subject.isInGroup("aevora-installer")'):
            self.assertIn(required, rule)
        helper = (image / "usr/local/libexec/aevora-calamares").read_text()
        self.assertIn("grep -qw 'boot=live' /proc/cmdline", helper)
        self.assertIn("[ -d /run/live ]", helper)
        self.assertIn('exit 77', helper)
        self.assertIn('exec /usr/bin/calamares', helper)

    def test_installed_mode_cannot_launch_even_with_overlay_root(self):
        def fake_read_text(path, **kwargs):
            if str(path) == "/proc/cmdline":
                return "quiet root=/dev/sda1 boot=liveish"
            return "31 25 0:35 / / rw - overlay overlay rw"

        with mock.patch.object(installer.Path, "read_text", autospec=True, side_effect=fake_read_text), \
             mock.patch.object(installer.Path, "is_dir", return_value=False):
            self.assertFalse(installer.live_mode()["live"])

        server = ThreadingHTTPServer(("127.0.0.1", 0), installer.InstallerHandler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with mock.patch.object(installer, "live_mode", return_value={"mode": "Installed", "live": False}), \
                 mock.patch.object(installer.subprocess, "Popen") as launch:
                status, payload = request_json(server.server_port, "/launch", "POST")
                self.assertEqual(status, 409)
                self.assertEqual(payload["error"], "installer_live_only")
                launch.assert_not_called()
        finally:
            server.shutdown()
            thread.join(timeout=3)
            server.server_close()

    def test_live_launch_preserves_graphical_session_environment(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), installer.InstallerHandler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with mock.patch.object(installer, "live_mode", return_value={"mode": "Live USB", "live": True}), \
                 mock.patch.object(installer, "CALAMARES_HELPER", sys.executable), \
                 mock.patch.object(installer, "PKEXEC", sys.executable), \
                 mock.patch.dict(os.environ, {"DISPLAY": ":0", "XAUTHORITY": "/tmp/auth", "XDG_RUNTIME_DIR": "/run/user/1000"}), \
                 mock.patch.object(installer.subprocess, "Popen") as launch:
                status, payload = request_json(server.server_port, "/launch", "POST")
                self.assertEqual((status, payload), (202, {"status": "installer_started"}))
                self.assertEqual(launch.call_args.args[0], [sys.executable, sys.executable])
                self.assertEqual(launch.call_args.kwargs["env"]["DISPLAY"], ":0")
                self.assertEqual(launch.call_args.kwargs["env"]["XAUTHORITY"], "/tmp/auth")
        finally:
            server.shutdown()
            thread.join(timeout=3)
            server.server_close()

    def test_preinstall_check_rejects_malformed_request_as_json(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), installer.InstallerHandler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            status, payload = request_json(server.server_port, "/preinstall/check",
                                           "POST", {"unexpected": "value"})
            self.assertEqual(status, 400)
            self.assertEqual(payload["error"], "unknown_field")
        finally:
            server.shutdown()
            thread.join(timeout=3)
            server.server_close()


if __name__ == "__main__":
    unittest.main()