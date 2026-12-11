"""Regression coverage for the build ISO pre-build refusal gate."""

from __future__ import annotations

import os
import json
import re
import signal
import shlex
import shutil
import subprocess
import tempfile
import time
import tomllib
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).parents[1]
BUILD_SCRIPT = PROJECT_ROOT / "scripts" / "build-iso.sh"
REPLIT_CONFIG = PROJECT_ROOT / ".replit"


class BuildIsoPreflightTests(unittest.TestCase):
    def test_project_runs_release_script_lint_as_a_validation_workflow(self):
        config = tomllib.loads(REPLIT_CONFIG.read_text(encoding="utf-8"))
        workflows = config.get("workflows", {}).get("workflow", [])

        project_workflow = next(
            (workflow for workflow in workflows if workflow.get("name") == "Project"),
            None,
        )
        if project_workflow is None:
            self.fail("the .replit Project workflow must remain defined")
        project_tasks = project_workflow.get("tasks", [])
        self.assertTrue(
            any(
                task.get("task") == "workflow.run"
                and task.get("args") == "release-script-lint"
                for task in project_tasks
            ),
            "the Project workflow must invoke release-script-lint",
        )

        lint_workflow = next(
            (
                workflow
                for workflow in workflows
                if workflow.get("name") == "release-script-lint"
            ),
            None,
        )
        if lint_workflow is None:
            self.fail("the .replit release-script-lint workflow must remain defined")
        self.assertIs(
            lint_workflow.get("metadata", {}).get("isValidation"),
            True,
            "release-script-lint must remain marked as a validation workflow",
        )

        lint_tasks = lint_workflow.get("tasks", [])
        shell_task = next(
            (task for task in lint_tasks if task.get("task") == "shell.exec"),
            None,
        )
        if shell_task is None:
            self.fail("release-script-lint must define a shell.exec task")
        self.assertEqual(
            shell_task.get("args"),
            "bash scripts/lint-shell.sh",
            "release-script-lint must continue running bash scripts/lint-shell.sh",
        )

    def test_validation_workflow_and_iso_preflight_use_same_python_gate(self):
        replit_text = REPLIT_CONFIG.read_text(encoding="utf-8")
        workflow_match = re.search(
            r'name = "local-service-smoke".*?args = "([^"]+)"',
            replit_text,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(
            workflow_match,
            "the local-service-smoke validation workflow must define a shell command",
        )
        validation_steps = workflow_match.group(1).split(" && ")
        self.assertEqual(
            validation_steps[0],
            "bash -n scripts/build-iso.sh",
            "the validation workflow must syntax-check the ISO builder first",
        )
        self.assertIn(
            "bash scripts/lint-shell.sh",
            validation_steps,
            "the validation workflow must lint all tracked shell entrypoints",
        )

        build_text = BUILD_SCRIPT.read_text(encoding="utf-8")
        build_steps = re.findall(
            r"(python3 -m (?:compileall -q services tests|"
            r"unittest tests\.test_local_services -v))",
            build_text,
        )
        python_validation_steps = [
            step for step in validation_steps if step.startswith("python3 -m ")
        ]

        self.assertEqual(
            build_steps,
            python_validation_steps,
            "the ISO preflight Python gate must stay aligned with the validation workflow",
        )
        self.assertLess(
            build_steps.index("python3 -m compileall -q services tests"),
            build_steps.index("python3 -m unittest tests.test_local_services -v"),
            "the ISO preflight must compile Python before running the service smoke test",
        )

    def test_compile_first_gate_rejects_isolated_invalid_python_before_smoke_test(self):
        with tempfile.TemporaryDirectory(prefix="aevora-syntax-gate-test-") as directory:
            state = Path(directory)
            services = state / "services"
            tests = state / "tests"
            services.mkdir()
            tests.mkdir()
            invalid_source = services / "broken.py"
            invalid_source.write_text("def broken(:\n    pass\n", encoding="utf-8")
            smoke_marker = state / "smoke-started"

            command = (
                "python3 -m compileall -q services tests"
                f" && printf 'started\\n' > {shlex.quote(str(smoke_marker))}"
            )
            result = subprocess.run(
                ["bash", "-o", "pipefail", "-c", command],
                cwd=state,
                env=os.environ.copy(),
                capture_output=True,
                text=True,
                check=False,
            )

            diagnostics = result.stdout + result.stderr
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("SyntaxError", diagnostics)
            self.assertIn("broken.py", diagnostics)
            self.assertFalse(
                smoke_marker.exists(),
                "the follow-on service smoke command must not run after compileall fails",
            )

    def test_real_iso_preflight_rejects_malformed_source_tree_without_building(self):
        with tempfile.TemporaryDirectory(prefix="aevora-build-iso-preflight-test-") as directory:
            state = Path(directory)
            services = state / "services"
            tests = state / "tests"
            services.mkdir()
            tests.mkdir()
            (services / "broken.py").write_text(
                "def broken(:\n    pass\n",
                encoding="utf-8",
            )

            result = subprocess.run(
                [str(BUILD_SCRIPT), "--preflight-only", str(state)],
                cwd=PROJECT_ROOT,
                env=os.environ.copy(),
                capture_output=True,
                text=True,
                check=False,
            )

            diagnostics = result.stdout + result.stderr
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("SyntaxError", diagnostics)
            self.assertIn("broken.py", diagnostics)
            self.assertIn(
                "refusing to run the local service smoke test or live-build",
                diagnostics,
            )
            self.assertIn("Both commands skipped.", diagnostics)
            self.assertNotIn(
                "[build-iso] Running local service smoke test before live-build...",
                diagnostics,
            )
            self.assertFalse(
                (state / "iso").exists(),
                "preflight-only mode must not create image artifacts",
            )

    def test_failed_python_syntax_check_refuses_before_smoke_test_or_live_build(self):
        with tempfile.TemporaryDirectory(prefix="aevora-build-iso-test-") as directory:
            state = Path(directory)
            workspace = state / "workspace"
            shutil.copytree(
                PROJECT_ROOT,
                workspace,
                ignore=shutil.ignore_patterns(
                    ".agents",
                    ".git",
                    ".local",
                    "artifacts",
                    "node_modules",
                ),
            )
            dist_dir = workspace / "iso" / "dist"
            dist_dir.mkdir(parents=True, exist_ok=True)
            iso_name = "Aevora-OS-1.0-amd64.iso"
            stale_outputs = (
                dist_dir / iso_name,
                dist_dir / "SHA256SUMS",
                dist_dir / "SHA256SUMS.asc",
                dist_dir / "Aevora-OS-1.0-amd64.build-info.txt",
            )
            for stale_output in stale_outputs:
                stale_output.write_text("stale release output\n", encoding="utf-8")

            fake_bin = state / "bin"
            fake_bin.mkdir()
            invocation_log = state / "invocations.log"

            for command_name in (
                "git",
                "xorriso",
                "debootstrap",
                "sha256sum",
                "tar",
            ):
                self._write_command_shim(fake_bin / command_name)

            self._write_command_shim(
                fake_bin / "id",
                body='printf "0\\n"',
            )
            self._write_command_shim(
                fake_bin / "lb",
                body='printf "lb %s\\n" "$*" >> "$FAKE_COMMAND_LOG"',
            )
            self._write_command_shim(
                fake_bin / "python3",
                body=(
                    'printf "python3 %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'if [ "$1" = "-m" ] && [ "$2" = "compileall" ]; then\n'
                    '  printf "  File \\"services/broken.py\\", line 1\\n" >&2\n'
                    '  printf "    broken syntax\\n" >&2\n'
                    "  exit 1\n"
                    "fi\n"
                ),
            )

            environment = os.environ.copy()
            environment["PATH"] = f"{fake_bin}{os.pathsep}{environment['PATH']}"
            environment["FAKE_COMMAND_LOG"] = str(invocation_log)

            result = subprocess.run(
                [str(workspace / "scripts" / "build-iso.sh")],
                cwd=workspace,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn('File "services/broken.py", line 1', result.stderr)
            self.assertIn("broken syntax", result.stderr)
            self.assertIn(
                "[build-iso] ERROR: Python syntax check failed; "
                "refusing to run the local service smoke test or live-build.",
                result.stderr,
            )
            self.assertIn("release outputs were removed", result.stderr)
            for stale_output in stale_outputs:
                self.assertFalse(
                    stale_output.exists(),
                    f"preflight failures must remove {stale_output.name}",
                )

            invocations = invocation_log.read_text(encoding="utf-8")
            self.assertIn("python3 -m compileall -q services tests", invocations)
            self.assertNotIn("tests.test_local_services", invocations)
            self.assertNotIn("lb config", invocations)
            self.assertNotIn("lb build", invocations)

    def test_missing_dependency_removes_stale_release_outputs_before_preflight(self):
        with tempfile.TemporaryDirectory(prefix="aevora-build-iso-dependency-test-") as directory:
            state = Path(directory)
            workspace = state / "workspace"
            shutil.copytree(
                PROJECT_ROOT,
                workspace,
                ignore=shutil.ignore_patterns(
                    ".agents",
                    ".git",
                    ".local",
                    "artifacts",
                    "node_modules",
                ),
            )
            dist_dir = workspace / "iso" / "dist"
            dist_dir.mkdir(parents=True, exist_ok=True)
            iso_name = "Aevora-OS-1.0-amd64.iso"
            stale_outputs = (
                dist_dir / iso_name,
                dist_dir / "SHA256SUMS",
                dist_dir / "SHA256SUMS.asc",
                dist_dir / "Aevora-OS-1.0-amd64.build-info.txt",
            )
            for stale_output in stale_outputs:
                stale_output.write_text("stale release output\n", encoding="utf-8")

            fake_bin = state / "bin"
            fake_bin.mkdir()
            fake_bin.joinpath("bash").symlink_to("/bin/bash")
            fake_bin.joinpath("dirname").symlink_to("/usr/bin/dirname")
            fake_bin.joinpath("rm").symlink_to("/bin/rm")
            fake_bin.joinpath("mkdir").symlink_to(shutil.which("mkdir"))
            fake_bin.joinpath("flock").symlink_to(shutil.which("flock"))
            invocation_log = state / "invocations.log"
            for command_name in (
                "git",
                "python3",
                "lb",
                "xorriso",
                "debootstrap",
                "tar",
            ):
                self._write_command_shim(fake_bin / command_name)

            environment = os.environ.copy()
            environment.update(
                {
                    "PATH": str(fake_bin),
                    "FAKE_COMMAND_LOG": str(invocation_log),
                }
            )

            result = subprocess.run(
                [str(workspace / "scripts" / "build-iso.sh")],
                cwd=workspace,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn(
                "[build-iso] ERROR: sha256sum is required.",
                result.stderr,
            )
            for stale_output in stale_outputs:
                self.assertFalse(
                    stale_output.exists(),
                    f"dependency failures must remove {stale_output.name}",
                )
            self.assertFalse(
                invocation_log.exists(),
                "the dependency check must fail before invoking build commands",
            )

    def test_failed_local_service_smoke_test_refuses_before_live_build(self):
        with tempfile.TemporaryDirectory(prefix="aevora-build-iso-test-") as directory:
            state = Path(directory)
            fake_bin = state / "bin"
            fake_bin.mkdir()
            invocation_log = state / "invocations.log"

            for command_name in (
                "git",
                "xorriso",
                "debootstrap",
                "sha256sum",
                "tar",
            ):
                self._write_command_shim(fake_bin / command_name)

            self._write_command_shim(
                fake_bin / "id",
                body='printf "0\\n"',
            )
            self._write_command_shim(
                fake_bin / "lb",
                body='printf "lb %s\\n" "$*" >> "$FAKE_COMMAND_LOG"',
            )
            self._write_command_shim(
                fake_bin / "python3",
                body=(
                    'printf "python3 %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'if [ "$1" = "-m" ] && [ "$2" = "unittest" ] && '
                    '[ "$3" = "tests.test_local_services" ]; then\n'
                    '  printf "deliberate local service smoke failure\\n" >&2\n'
                    "  exit 1\n"
                    "fi\n"
                ),
            )

            environment = os.environ.copy()
            environment["PATH"] = f"{fake_bin}{os.pathsep}{environment['PATH']}"
            environment["FAKE_COMMAND_LOG"] = str(invocation_log)

            result = subprocess.run(
                [str(BUILD_SCRIPT)],
                cwd=PROJECT_ROOT,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn(
                "[build-iso] ERROR: local service smoke test failed; "
                "refusing to run live-build.",
                result.stderr,
            )
            self.assertIn("deliberate local service smoke failure", result.stderr)

            invocations = invocation_log.read_text(encoding="utf-8")
            self.assertLess(
                invocations.index("compileall -q services tests"),
                invocations.index("tests.test_local_services"),
            )
            self.assertNotIn("lb config", invocations)
            self.assertNotIn("lb build", invocations)

    def test_passing_preflight_stages_image_before_live_build(self):
        with tempfile.TemporaryDirectory(prefix="aevora-build-iso-success-test-") as directory:
            state = Path(directory)
            workspace = state / "workspace"
            shutil.copytree(
                PROJECT_ROOT,
                workspace,
                ignore=shutil.ignore_patterns(
                    ".agents",
                    ".git",
                    ".local",
                    "artifacts",
                    "node_modules",
                ),
            )

            fake_bin = state / "bin"
            fake_bin.mkdir()
            invocation_log = state / "invocations.log"

            for command_name in ("git", "debootstrap"):
                self._write_command_shim(fake_bin / command_name)
            self._write_iso_extractor_shim(fake_bin / "xorriso")
            self._write_host_shims(fake_bin)

            self._write_command_shim(
                fake_bin / "id",
                body=(
                    'printf "id %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'printf "0\\n"'
                ),
            )
            self._write_command_shim(
                fake_bin / "python3",
                body=(
                    'printf "python3 %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'exec "$REAL_PYTHON3" "$@"'
                ),
            )
            self._write_command_shim(
                fake_bin / "tar",
                body=(
                    'printf "tar %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'exec "$REAL_TAR" "$@"'
                ),
            )
            self._write_command_shim(
                fake_bin / "sha256sum",
                body=(
                    'printf "sha256sum %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'exec "$REAL_SHA256SUM" "$@"'
                ),
            )
            self._write_command_shim(
                fake_bin / "gpg",
                body=(
                    'printf "gpg %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'output=""\n'
                    'previous=""\n'
                    'for argument in "$@"; do\n'
                    '  if [ "$previous" = "--output" ]; then output="$argument"; fi\n'
                    '  previous="$argument"\n'
                    'done\n'
                    'printf "test detached signature\\n" > "$output"'
                ),
            )
            self._write_command_shim(
                fake_bin / "lb",
                body=(
                    'printf "lb %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'if [ "$1" = "build" ]; then\n'
                    '  printf "controlled test image\\n" > aevora-test.iso\n'
                    'elif [ "$1" = "--version" ]; then\n'
                    '  printf "live-build 0.0-test\\n"\n'
                    "fi"
                ),
            )

            environment = os.environ.copy()
            environment.update(
                {
                    "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
                    "FAKE_COMMAND_LOG": str(invocation_log),
                    "REAL_PYTHON3": shutil.which("python3") or "",
                    "REAL_SHA256SUM": shutil.which("sha256sum") or "",
                    "REAL_TAR": shutil.which("tar") or "",
                    "RELEASE_SIGNING_KEY": "test-release-key",
                    "SOURCE_DATE_EPOCH": "1",
                }
            )
            environment.update(self._host_environment(state))

            result = subprocess.run(
                [str(workspace / "scripts" / "build-iso.sh")],
                cwd=workspace,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(
                result.returncode,
                0,
                msg=f"successful isolated build failed:\n{result.stdout}\n{result.stderr}",
            )
            invocations = invocation_log.read_text(encoding="utf-8").splitlines()

            compile_index = next(
                index
                for index, invocation in enumerate(invocations)
                if invocation == "python3 -m compileall -q services tests"
            )
            smoke_index = next(
                index
                for index, invocation in enumerate(invocations)
                if invocation == "python3 -m unittest tests.test_local_services -v"
            )
            staging_index = next(
                index
                for index, invocation in enumerate(invocations)
                if invocation.startswith("tar --sort=name ")
            )
            live_build_index = next(
                index
                for index, invocation in enumerate(invocations)
                if invocation.startswith("lb config --mode debian ")
            )
            self.assertLess(
                compile_index,
                smoke_index,
                "the compile gate must pass before the local service smoke test",
            )
            self.assertLess(
                smoke_index,
                staging_index,
                "image staging must wait for both passing preflight checks",
            )
            self.assertLess(
                staging_index,
                live_build_index,
                "live-build configuration must wait for staged image inputs",
            )
            self.assertIn("lb build", invocations)
            self.assertTrue(
                any(
                    "--bootloaders grub-pc,grub-efi" in invocation
                    for invocation in invocations
                    if invocation.startswith("lb config ")
                ),
                "the hybrid ISO must configure both BIOS and UEFI bootloaders",
            )

            staged = workspace / "iso" / "build" / "config" / "includes.chroot"
            self.assertEqual(
                (staged / "etc" / "aevora" / "build-profile").read_text(encoding="utf-8"),
                "minimal\n",
            )
            for native_file in (
                "usr/bin/aevora-welcome",
                "usr/bin/aevora-app-center",
                "usr/lib/aevora/native/aevora_native/welcome.py",
                "usr/lib/aevora/native/aevora_native/catalog.py",
                "usr/share/applications/aevora-app-center.desktop",
                "etc/xdg/autostart/aevora-welcome.desktop",
                "usr/share/aevora/catalog.json",
                "usr/share/backgrounds/aevora/aevora-home-wallpaper.png",
            ):
                self.assertTrue((staged / native_file).is_file(), native_file)
            # The minimal profile is a native system without the browser
            # desktop, local services or their privileged helpers.
            for full_only in (
                "opt/aevora",
                "etc/systemd/system/aevora-prototype.service",
                "etc/xdg/autostart/aevora-browser.desktop",
                "usr/local/libexec/aevora-package-helper",
                "etc/polkit-1/rules.d/50-aevora-packages.rules",
                "etc/apt/sources.list.d/aevora.sources",
            ):
                self.assertFalse((staged / full_only).exists(), full_only)
            for bootloader in ("grub-pc", "grub-efi"):
                self.assertTrue(
                    (
                        workspace / "iso" / "build" / "config" / "bootloaders"
                        / bootloader / "aevora-boot-art.png"
                    ).is_file()
                )
            build_logs = list((workspace / "iso" / "logs").glob("build-*/lb-build.log"))
            self.assertEqual(len(build_logs), 1)

            iso_path = (
                workspace
                / "iso"
                / "dist"
                / "Aevora-OS-1.0-amd64.iso"
            )
            self.assertTrue(iso_path.is_file())
            checksum_path = iso_path.with_name("SHA256SUMS")
            self.assertTrue(checksum_path.is_file())
            checksum_result = subprocess.run(
                ["sha256sum", "-c", checksum_path.name],
                cwd=checksum_path.parent,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                checksum_result.returncode,
                0,
                msg=(
                    "generated ISO checksum did not validate:\n"
                    f"{checksum_result.stdout}\n{checksum_result.stderr}"
                ),
            )
            self.assertIn(f"{iso_path.name}: OK", checksum_result.stdout)

            signature_path = iso_path.with_name("SHA256SUMS.asc")
            self.assertEqual(
                signature_path.read_text(encoding="utf-8"),
                "test detached signature\n",
            )

            build_info_path = iso_path.with_name("Aevora-OS-1.0-amd64.build-info.txt")
            self.assertTrue(build_info_path.is_file())
            build_info = build_info_path.read_text(encoding="utf-8")
            for expected_field in (
                f"Aevora OS image: {iso_path.name}",
                "Version: 1.0",
                "Profile: minimal",
                "Bootloaders: GRUB (Legacy BIOS and UEFI)",
                "Architecture: amd64",
                "SOURCE_DATE_EPOCH: 1",
                "live-build: live-build 0.0-test",
                f"Release signature: {signature_path.name}",
                (
                    "Signature verification: gpg --verify "
                    f"iso/dist/{signature_path.name} iso/dist/SHA256SUMS"
                ),
            ):
                self.assertIn(expected_field, build_info)

            # A second build with an unextractable image must refuse even
            # when lb writes the same controlled text image as above.
            self._write_command_shim(
                fake_bin / "xorriso",
                body='printf "cannot extract ISO boot menu\\n" >&2\nexit 1',
            )
            rejected = subprocess.run(
                [str(workspace / "scripts" / "build-iso.sh")],
                cwd=workspace,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("xorriso cannot read the ISO file system", rejected.stderr)
            for output in (iso_path, checksum_path, signature_path, build_info_path):
                self.assertFalse(output.exists(), "uninspectable images must not be released")

        self.assertFalse(
            state.exists(),
            "the temporary workspace must remove staged and generated build state",
        )

    def test_full_profile_stages_aevora_services_and_records_profile(self):
        with tempfile.TemporaryDirectory(prefix="aevora-build-iso-full-test-") as directory:
            state = Path(directory)
            workspace = state / "workspace"
            shutil.copytree(
                PROJECT_ROOT,
                workspace,
                ignore=shutil.ignore_patterns(
                    ".agents", ".git", ".local", "artifacts", "node_modules", "backups",
                    "attached_assets", "dist", "logs",
                ),
            )
            fake_bin = state / "bin"
            fake_bin.mkdir()
            self._write_command_shim(fake_bin / "git", body="exit 1")
            self._write_command_shim(fake_bin / "debootstrap")
            self._write_iso_extractor_shim(fake_bin / "xorriso")
            self._write_host_shims(fake_bin)
            self._write_command_shim(fake_bin / "id", body='printf "0\\n"')
            self._write_command_shim(
                fake_bin / "lb",
                body=(
                    'if [ "$1" = "build" ]; then\n'
                    '  printf "controlled test image\\n" > aevora-test.iso\n'
                    "fi"
                ),
            )
            environment = os.environ.copy()
            environment.update(
                {
                    "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
                    "FAKE_COMMAND_LOG": str(state / "invocations.log"),
                    "AEVORA_PROFILE": "full",
                    "AEVORA_PRODUCT_VERSION": "9.0.0.1",
                }
            )
            environment.pop("RELEASE_SIGNING_KEY", None)
            environment.pop("SOURCE_DATE_EPOCH", None)
            environment.update(self._host_environment(state))

            result = subprocess.run(
                [str(workspace / "scripts" / "build-iso.sh")],
                cwd=workspace,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
            staged = workspace / "iso" / "build" / "config" / "includes.chroot"
            self.assertEqual(
                (staged / "etc" / "aevora" / "build-profile").read_text(encoding="utf-8"),
                "full\n",
            )
            for full_file in (
                "opt/aevora/branding/aevora-boot-art.png",
                "opt/aevora/apps/packages/catalog.json",
                "etc/systemd/system/aevora-prototype.service",
                "usr/local/libexec/aevora-package-helper",
                "usr/bin/aevora-welcome",
            ):
                self.assertTrue((staged / full_file).exists(), full_file)
            source = staged / "etc/apt/sources.list.d/aevora.sources"
            self.assertTrue(source.exists())
            source_text = source.read_text(encoding="utf-8")
            self.assertIn(
                "URIs: https://aevora-release-hub.replit.app/api/apt/stable/",
                source_text,
            )
            self.assertIn("Suites: trixie", source_text)
            self.assertIn(
                "Signed-By: /usr/share/keyrings/aevora-archive-keyring.gpg",
                source_text,
            )
            self.assertEqual(
                json.loads((staged / "usr/share/aevora/version.json").read_text())["version"],
                "9.0.0.1",
            )
            self.assertEqual(
                json.loads((staged / "opt/aevora/version.json").read_text())["version"],
                "9.0.0.1",
            )
            self.assertIn(
                'VERSION_ID="9.0.0.1"',
                (workspace / "iso/build/config/hooks/live/9400-aevora-branding.hook.chroot").read_text(),
            )
            build_info = (
                workspace / "iso" / "dist" / "Aevora-OS-9.0.0.1-amd64.build-info.txt"
            ).read_text(encoding="utf-8")
            self.assertIn("Version: 9.0.0.1", build_info)
            self.assertIn("Profile: full", build_info)
            self.assertIn("Aevora repository suite: trixie", build_info)
            self.assertIn("Aevora repository URI: https://aevora-release-hub.replit.app/api/apt/stable/", build_info)
            self.assertIn("SOURCE_DATE_EPOCH: 946684800", build_info)
            self.assertIn("Source revision: archive-source", build_info)
            self.assertIn("Release signature: not generated", build_info)

    def test_unknown_profile_is_refused_before_any_build_step(self):
        environment = os.environ.copy()
        environment["AEVORA_PROFILE"] = "desktop"
        result = subprocess.run(
            [str(BUILD_SCRIPT)],
            cwd=PROJECT_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("AEVORA_PROFILE must be 'minimal' or 'full'", result.stderr)

    def test_reproducibility_check_compares_two_isolated_builds(self):
        with tempfile.TemporaryDirectory(prefix="aevora-reproducibility-test-") as directory:
            state = Path(directory)
            fake_bin = state / "bin"
            fake_bin.mkdir()
            invocation_log = state / "invocations.log"

            for command_name in ("debootstrap",):
                self._write_command_shim(fake_bin / command_name)
            self._write_iso_extractor_shim(fake_bin / "xorriso")
            self._write_host_shims(fake_bin)

            self._write_command_shim(
                fake_bin / "id",
                body='printf "0\\n"',
            )
            self._write_command_shim(
                fake_bin / "python3",
                body='exec "$REAL_PYTHON3" "$@"',
            )
            self._write_command_shim(
                fake_bin / "tar",
                body=(
                    'printf "tar %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'exec "$REAL_TAR" "$@"'
                ),
            )
            self._write_command_shim(
                fake_bin / "sha256sum",
                body='exec "$REAL_SHA256SUM" "$@"',
            )
            self._write_command_shim(
                fake_bin / "lb",
                body=(
                    'printf "lb %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'if [ "$1" = "build" ]; then\n'
                    '  printf "deterministic test image\\n" > '
                    "Aevora-OS-1.0-amd64.iso\n"
                    "fi\n"
                    'if [ "$1" = "--version" ]; then\n'
                    '  printf "live-build 0.0-test\\n"\n'
                    "fi"
                ),
            )

            environment = os.environ.copy()
            environment.update(
                {
                    "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
                    "FAKE_COMMAND_LOG": str(invocation_log),
                    "REAL_PYTHON3": shutil.which("python3") or "",
                    "REAL_TAR": shutil.which("tar") or "",
                    "REAL_SHA256SUM": shutil.which("sha256sum") or "",
                    "SOURCE_DATE_EPOCH": "123",
                }
            )
            environment.update(self._host_environment(state))

            result = subprocess.run(
                [str(BUILD_SCRIPT), "--reproducibility-check"],
                cwd=PROJECT_ROOT,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )

            diagnostics = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, msg=diagnostics)
            self.assertIn("Source revision:", result.stdout)
            self.assertIn("SOURCE_DATE_EPOCH: 123", result.stdout)
            self.assertIn("Build 1 SHA256:", result.stdout)
            self.assertIn("Build 2 SHA256:", result.stdout)
            self.assertIn(
                "Reproducibility check passed: both clean builds produced the same ISO.",
                result.stdout,
            )
            self.assertEqual(result.stderr, "", msg=result.stderr)
            self.assertEqual(
                invocation_log.read_text(encoding="utf-8").count("lb build"),
                2,
            )

    def test_reproducibility_check_keeps_diagnostics_when_hashes_differ(self):
        with tempfile.TemporaryDirectory(prefix="aevora-reproducibility-failure-test-") as directory:
            state = Path(directory)
            fake_bin = state / "bin"
            fake_bin.mkdir()
            invocation_log = state / "invocations.log"
            counter = state / "build-count"
            counter.write_text("0", encoding="utf-8")

            for command_name in ("debootstrap",):
                self._write_command_shim(fake_bin / command_name)
            self._write_iso_extractor_shim(fake_bin / "xorriso")
            self._write_host_shims(fake_bin)

            self._write_command_shim(
                fake_bin / "id",
                body='printf "0\\n"',
            )
            self._write_command_shim(
                fake_bin / "python3",
                body='exec "$REAL_PYTHON3" "$@"',
            )
            self._write_command_shim(
                fake_bin / "tar",
                body='exec "$REAL_TAR" "$@"',
            )
            self._write_command_shim(
                fake_bin / "sha256sum",
                body='exec "$REAL_SHA256SUM" "$@"',
            )
            self._write_command_shim(
                fake_bin / "lb",
                body=(
                    'if [ "$1" = "build" ]; then\n'
                    '  build_number="$(cat "$FAKE_BUILD_COUNT")"\n'
                    '  build_number=$((build_number + 1))\n'
                    '  printf "%s\\n" "$build_number" > "$FAKE_BUILD_COUNT"\n'
                    '  printf "nondeterministic test image %s\\n" "$build_number" > '
                    "Aevora-OS-1.0-amd64.iso\n"
                    "fi\n"
                    'if [ "$1" = "--version" ]; then\n'
                    '  printf "live-build 0.0-test\\n"\n'
                    "fi"
                ),
            )

            environment = os.environ.copy()
            environment.update(
                {
                    "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
                    "FAKE_BUILD_COUNT": str(counter),
                    "REAL_PYTHON3": shutil.which("python3") or "",
                    "REAL_TAR": shutil.which("tar") or "",
                    "REAL_SHA256SUM": shutil.which("sha256sum") or "",
                    "SOURCE_DATE_EPOCH": "123",
                }
            )
            environment.update(self._host_environment(state))

            result = subprocess.run(
                [str(BUILD_SCRIPT), "--reproducibility-check"],
                cwd=PROJECT_ROOT,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )

            diagnostics = result.stdout + result.stderr
            self.assertNotEqual(result.returncode, 0, msg=diagnostics)
            self.assertIn(
                "reproducibility check FAILED; ISO SHA-256 values differ",
                result.stderr,
            )
            self.assertIn("Build 1 size:", result.stderr)
            self.assertIn("Build 2 size:", result.stderr)
            self.assertIn("First differing byte (cmp -l):", result.stderr)
            workspace_match = re.search(
                r"Reproducibility workspace retained: (.+)",
                result.stderr,
            )
            self.assertIsNotNone(workspace_match, msg=result.stderr)
            retained_workspace = Path(workspace_match.group(1).strip())
            self.assertTrue(retained_workspace.is_dir())
            self.assertTrue((retained_workspace / "build-1.log").is_file())
            self.assertTrue((retained_workspace / "build-2.log").is_file())
            shutil.rmtree(retained_workspace)

    def test_failed_live_build_removes_stale_release_outputs_and_keeps_diagnostics(self):
        with tempfile.TemporaryDirectory(prefix="aevora-build-iso-failure-test-") as directory:
            state = Path(directory)
            workspace = state / "workspace"
            shutil.copytree(
                PROJECT_ROOT,
                workspace,
                ignore=shutil.ignore_patterns(
                    ".agents",
                    ".git",
                    ".local",
                    "artifacts",
                    "node_modules",
                ),
            )

            dist_dir = workspace / "iso" / "dist"
            dist_dir.mkdir(parents=True, exist_ok=True)
            iso_name = "Aevora-OS-1.0-amd64.iso"
            stale_outputs = (
                dist_dir / iso_name,
                dist_dir / "SHA256SUMS",
                dist_dir / "SHA256SUMS.asc",
                dist_dir / "Aevora-OS-1.0-amd64.build-info.txt",
            )
            for stale_output in stale_outputs:
                stale_output.write_text("stale release output\n", encoding="utf-8")

            fake_bin = state / "bin"
            fake_bin.mkdir()
            invocation_log = state / "invocations.log"

            for command_name in ("git", "debootstrap"):
                self._write_command_shim(fake_bin / command_name)
            self._write_iso_extractor_shim(fake_bin / "xorriso")
            self._write_host_shims(fake_bin)

            self._write_command_shim(
                fake_bin / "id",
                body='printf "0\\n"',
            )
            self._write_command_shim(
                fake_bin / "python3",
                body=(
                    'printf "python3 %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'exec "$REAL_PYTHON3" "$@"'
                ),
            )
            self._write_command_shim(
                fake_bin / "tar",
                body=(
                    'printf "tar %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'exec "$REAL_TAR" "$@"'
                ),
            )
            self._write_command_shim(
                fake_bin / "lb",
                body=(
                    'printf "lb %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'if [ "$1" = "build" ]; then\n'
                    '  printf "controlled live-build failure\\n" >&2\n'
                    "  exit 23\n"
                    "fi\n"
                    'if [ "$1" = "--version" ]; then\n'
                    '  printf "live-build 0.0-test\\n"\n'
                    "fi"
                ),
            )

            environment = os.environ.copy()
            environment.update(
                {
                    "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
                    "FAKE_COMMAND_LOG": str(invocation_log),
                    "REAL_PYTHON3": shutil.which("python3") or "",
                    "REAL_TAR": shutil.which("tar") or "",
                    "SOURCE_DATE_EPOCH": "1",
                }
            )
            environment.update(self._host_environment(state))

            result = subprocess.run(
                [str(workspace / "scripts" / "build-iso.sh")],
                cwd=workspace,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("controlled live-build failure", result.stderr)
            self.assertIn("release outputs were removed", result.stderr)
            self.assertNotIn("[build-iso] ISO output:", result.stdout)
            for stale_output in stale_outputs:
                self.assertFalse(
                    stale_output.exists(),
                    f"failed builds must not leave {stale_output.name} looking current",
                )
            self.assertTrue(
                (workspace / "iso" / "build" / "config").is_dir(),
                "the live-build work directory must remain for failure diagnostics",
            )

            invocations = invocation_log.read_text(encoding="utf-8")
            self.assertIn("lb build", invocations)

        self.assertFalse(
            state.exists(),
            "the temporary workspace must remove staged and generated build state",
        )

    def test_interrupted_live_build_removes_release_outputs_and_keeps_diagnostics(self):
        with tempfile.TemporaryDirectory(
            prefix="aevora-build-iso-interruption-test-"
        ) as directory:
            state = Path(directory)
            workspace = state / "workspace"
            shutil.copytree(
                PROJECT_ROOT,
                workspace,
                ignore=shutil.ignore_patterns(
                    ".agents",
                    ".git",
                    ".local",
                    "artifacts",
                    "node_modules",
                ),
            )

            dist_dir = workspace / "iso" / "dist"
            dist_dir.mkdir(parents=True, exist_ok=True)
            iso_name = "Aevora-OS-1.0-amd64.iso"
            release_outputs = (
                dist_dir / iso_name,
                dist_dir / "SHA256SUMS",
                dist_dir / "SHA256SUMS.asc",
                dist_dir / "Aevora-OS-1.0-amd64.build-info.txt",
            )
            for release_output in release_outputs:
                release_output.write_text("stale release output\n", encoding="utf-8")

            fake_bin = state / "bin"
            fake_bin.mkdir()
            invocation_log = state / "invocations.log"
            build_started = state / "live-build-started"

            for command_name in ("git", "xorriso", "debootstrap", "sha256sum"):
                self._write_command_shim(fake_bin / command_name)
            self._write_host_shims(fake_bin)

            self._write_command_shim(
                fake_bin / "id",
                body='printf "0\\n"',
            )
            self._write_command_shim(
                fake_bin / "python3",
                body=(
                    'printf "python3 %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    "exit 0"
                ),
            )
            self._write_command_shim(
                fake_bin / "tar",
                body=(
                    'printf "tar %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'exec "$REAL_TAR" "$@"'
                ),
            )
            self._write_command_shim(
                fake_bin / "lb",
                body=(
                    'printf "lb %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'if [ "$1" = "build" ]; then\n'
                    f"  : > {shlex.quote(str(build_started))}\n"
                    '  printf "simulated live-build interruption\\n" >&2\n'
                    "  while :; do sleep 1; done\n"
                    "fi"
                ),
            )

            environment = os.environ.copy()
            environment.update(
                {
                    "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
                    "FAKE_COMMAND_LOG": str(invocation_log),
                    "REAL_TAR": shutil.which("tar") or "",
                    "SOURCE_DATE_EPOCH": "1",
                }
            )
            environment.update(self._host_environment(state))

            process = subprocess.Popen(
                [str(workspace / "scripts" / "build-iso.sh")],
                cwd=workspace,
                env=environment,
                start_new_session=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            deadline = time.monotonic() + 30
            while not build_started.exists() and process.poll() is None:
                if time.monotonic() >= deadline:
                    process.kill()
                    self.fail("simulated live-build did not start before timeout")
                time.sleep(0.05)

            self.assertIsNone(
                process.poll(),
                "the simulated live-build must still be running before interruption",
            )
            os.killpg(process.pid, signal.SIGTERM)
            stdout, stderr = process.communicate(timeout=10)

            self.assertEqual(process.returncode, 143, msg=stderr)
            self.assertIn("simulated live-build interruption", stderr)
            self.assertIn(
                "build interrupted by SIGTERM; release outputs were removed",
                stderr,
            )
            self.assertNotIn("[build-iso] ISO output:", stdout)
            for release_output in release_outputs:
                self.assertFalse(
                    release_output.exists(),
                    f"interrupted builds must remove {release_output.name}",
                )
            self.assertTrue(
                (workspace / "iso" / "build" / "config").is_dir(),
                "the live-build work directory must remain for interruption diagnostics",
            )

            invocations = invocation_log.read_text(encoding="utf-8")
            self.assertIn("lb build", invocations)

        self.assertFalse(
            state.exists(),
            "the temporary workspace must remove staged and generated build state",
        )

    def test_failed_checksum_removes_partial_release_outputs_and_keeps_diagnostics(self):
        with tempfile.TemporaryDirectory(
            prefix="aevora-build-iso-post-build-failure-test-"
        ) as directory:
            state = Path(directory)
            workspace = state / "workspace"
            shutil.copytree(
                PROJECT_ROOT,
                workspace,
                ignore=shutil.ignore_patterns(
                    ".agents",
                    ".git",
                    ".local",
                    "artifacts",
                    "node_modules",
                ),
            )

            fake_bin = state / "bin"
            fake_bin.mkdir()
            invocation_log = state / "invocations.log"
            dist_dir = workspace / "iso" / "dist"
            iso_name = "Aevora-OS-1.0-amd64.iso"
            release_outputs = [
                dist_dir / iso_name,
                dist_dir / "SHA256SUMS",
                dist_dir / "SHA256SUMS.asc",
                dist_dir / "Aevora-OS-1.0-amd64.build-info.txt",
            ]
            dist_dir.mkdir(parents=True)
            for stale_output in release_outputs:
                stale_output.write_text("stale release output\n", encoding="utf-8")

            for command_name in ("git", "debootstrap"):
                self._write_command_shim(fake_bin / command_name)
            self._write_iso_extractor_shim(fake_bin / "xorriso")
            self._write_host_shims(fake_bin)

            self._write_command_shim(
                fake_bin / "id",
                body='printf "0\\n"',
            )
            self._write_command_shim(
                fake_bin / "python3",
                body=(
                    'printf "python3 %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'exec "$REAL_PYTHON3" "$@"'
                ),
            )
            self._write_command_shim(
                fake_bin / "tar",
                body=(
                    'printf "tar %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'exec "$REAL_TAR" "$@"'
                ),
            )
            self._write_command_shim(
                fake_bin / "sha256sum",
                body=(
                    'printf "sha256sum %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'printf "partial checksum content\\n"\n'
                    'printf "controlled checksum failure\\n" >&2\n'
                    "exit 29"
                ),
            )
            self._write_command_shim(
                fake_bin / "lb",
                body=(
                    'printf "lb %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'if [ "$1" = "build" ]; then\n'
                    f'  printf "controlled test image\\n" > {iso_name}\n'
                    "fi"
                ),
            )

            environment = os.environ.copy()
            environment.update(
                {
                    "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
                    "FAKE_COMMAND_LOG": str(invocation_log),
                    "REAL_PYTHON3": shutil.which("python3") or "",
                    "REAL_TAR": shutil.which("tar") or "",
                    "SOURCE_DATE_EPOCH": "1",
                }
            )
            environment.update(self._host_environment(state))

            result = subprocess.run(
                [str(workspace / "scripts" / "build-iso.sh")],
                cwd=workspace,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("controlled checksum failure", result.stderr)
            self.assertIn("release outputs were removed", result.stderr)
            self.assertNotIn("[build-iso] ISO output:", result.stdout)
            for release_output in release_outputs:
                self.assertFalse(
                    release_output.exists(),
                    f"post-build failures must remove {release_output.name}",
                )
            self.assertTrue(
                (workspace / "iso" / "build" / "config").is_dir(),
                "the live-build work directory must remain for failure diagnostics",
            )
            self.assertTrue(
                (workspace / "iso" / "build" / iso_name).is_file(),
                "the generated ISO must remain in the build directory for diagnostics",
            )

            invocations = invocation_log.read_text(encoding="utf-8")
            self.assertIn("lb build", invocations)
            self.assertIn("sha256sum", invocations)

        self.assertFalse(
            state.exists(),
            "the temporary workspace must remove staged and generated build state",
        )

    def test_interrupted_checksum_removes_release_outputs_and_keeps_diagnostics(self):
        with tempfile.TemporaryDirectory(
            prefix="aevora-build-iso-checksum-interruption-test-"
        ) as directory:
            state = Path(directory)
            workspace = state / "workspace"
            shutil.copytree(
                PROJECT_ROOT,
                workspace,
                ignore=shutil.ignore_patterns(
                    ".agents",
                    ".git",
                    ".local",
                    "artifacts",
                    "node_modules",
                ),
            )

            fake_bin = state / "bin"
            fake_bin.mkdir()
            invocation_log = state / "invocations.log"
            checksum_started = state / "checksum-started"
            dist_dir = workspace / "iso" / "dist"
            iso_name = "Aevora-OS-1.0-amd64.iso"
            release_outputs = (
                dist_dir / iso_name,
                dist_dir / "SHA256SUMS",
                dist_dir / "SHA256SUMS.asc",
                dist_dir / "Aevora-OS-1.0-amd64.build-info.txt",
            )

            for command_name in ("git", "debootstrap"):
                self._write_command_shim(fake_bin / command_name)
            self._write_iso_extractor_shim(fake_bin / "xorriso")
            self._write_host_shims(fake_bin)

            self._write_command_shim(
                fake_bin / "id",
                body='printf "0\\n"',
            )
            self._write_command_shim(
                fake_bin / "python3",
                body=(
                    'printf "python3 %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'exec "$REAL_PYTHON3" "$@"'
                ),
            )
            self._write_command_shim(
                fake_bin / "tar",
                body=(
                    'printf "tar %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'exec "$REAL_TAR" "$@"'
                ),
            )
            self._write_command_shim(
                fake_bin / "sha256sum",
                body=(
                    'printf "sha256sum %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    f'if [ "$1" = "{iso_name}" ]; then\n'
                    '  printf "partial checksum content\\n"\n'
                    f"  : > {shlex.quote(str(checksum_started))}\n"
                    "  while :; do sleep 1; done\n"
                    "fi\n"
                    'exec "$REAL_SHA256SUM" "$@"'
                ),
            )
            self._write_command_shim(
                fake_bin / "lb",
                body=(
                    'printf "lb %s\\n" "$*" >> "$FAKE_COMMAND_LOG"\n'
                    'if [ "$1" = "build" ]; then\n'
                    f'  printf "controlled test image\\n" > {iso_name}\n'
                    "fi"
                ),
            )

            environment = os.environ.copy()
            environment.update(
                {
                    "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
                    "FAKE_COMMAND_LOG": str(invocation_log),
                    "REAL_PYTHON3": shutil.which("python3") or "",
                    "REAL_SHA256SUM": shutil.which("sha256sum") or "",
                    "REAL_TAR": shutil.which("tar") or "",
                    "SOURCE_DATE_EPOCH": "1",
                }
            )
            environment.update(self._host_environment(state))

            process = subprocess.Popen(
                [str(workspace / "scripts" / "build-iso.sh")],
                cwd=workspace,
                env=environment,
                start_new_session=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            deadline = time.monotonic() + 30
            while not checksum_started.exists() and process.poll() is None:
                if time.monotonic() >= deadline:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.communicate(timeout=10)
                    self.fail("simulated checksum did not start before timeout")
                time.sleep(0.05)

            self.assertIsNone(
                process.poll(),
                "the simulated checksum must still be running before interruption",
            )
            self.assertEqual(
                (dist_dir / "SHA256SUMS").read_text(encoding="utf-8"),
                "partial checksum content\n",
            )
            os.killpg(process.pid, signal.SIGTERM)
            stdout, stderr = process.communicate(timeout=10)

            self.assertEqual(process.returncode, 143, msg=stderr)
            self.assertIn(
                "build interrupted by SIGTERM; release outputs were removed",
                stderr,
            )
            self.assertNotIn("[build-iso] ISO output:", stdout)
            for release_output in release_outputs:
                self.assertFalse(
                    release_output.exists(),
                    f"interrupted checksum work must remove {release_output.name}",
                )
            self.assertTrue(
                (workspace / "iso" / "build" / "config").is_dir(),
                "the live-build work directory must remain for interruption diagnostics",
            )
            self.assertTrue(
                (workspace / "iso" / "build" / iso_name).is_file(),
                "the generated ISO must remain in the build directory for diagnostics",
            )

            invocations = invocation_log.read_text(encoding="utf-8")
            self.assertIn("lb build", invocations)
            self.assertIn("sha256sum", invocations)

        self.assertFalse(
            state.exists(),
            "the temporary workspace must remove staged and generated build state",
        )

    @classmethod
    def _write_iso_extractor_shim(cls, path: Path) -> None:
        # Model the xorriso queries used by scripts/verify-iso.sh, not the
        # production image inspection. The menu comes from the staged config;
        # tests separately verify that an unreadable ISO is refused.
        cls._write_command_shim(
            path,
            body=(
                'if [ "$1" != "-indev" ] || [ ! -s "$2" ]; then exit 1; fi\n'
                'case "$3" in\n'
                '  -find)\n'
                '    for f in /live/vmlinuz /live/initrd.img /live/filesystem.squashfs '
                '/EFI/boot/bootx64.efi /boot/grub/grub.cfg; do printf "\'%s\'\\n" "$f"; done ;;\n'
                '  -report_el_torito)\n'
                '    printf "El Torito boot img :   1  BIOS  y   none  0x0000  0x00      4\\n"\n'
                '    printf "El Torito boot img :   2  UEFI  y   none  0x0000  0x00   8192\\n" ;;\n'
                '  -osirrox)\n'
                '    [ "$5" = "-extract" ] && [ "$6" = /boot/grub/grub.cfg ] || exit 1\n'
                '    cp config/bootloaders/grub-efi/grub.cfg "$7" ;;\n'
                '  *) exit 1 ;;\n'
                'esac'
            ),
        )

    @classmethod
    def _write_host_shims(cls, fake_bin: Path) -> None:
        # Debian build-host queries made by scripts/preflight.sh --host.
        cls._write_command_shim(
            fake_bin / "dpkg",
            body=(
                'if [ "$1" = "--print-architecture" ]; then printf "amd64\\n"; fi\n'
                'if [ "$1" = "--audit" ] && [ "${FAKE_DPKG_AUDIT:-0}" = "1" ]; then '
                'printf "interrupted package configuration\\n"; fi'
            ),
        )
        cls._write_command_shim(
            fake_bin / "df",
            body=(
                'case "$*" in\n'
                '  *-Pi*) printf "Filesystem Inodes IUsed IFree IUse%% Mounted on\\nfake 1000000 1 999999 1%% /\\n" ;;\n'
                '  *) printf "Filesystem 1024-blocks Used Available Capacity Mounted on\\nfake 104857600 1 104857599 1%% /\\n" ;;\n'
                'esac'
            ),
        )
        cls._write_command_shim(
            fake_bin / "mount",
            body=(
                'if [ "${FAKE_MOUNT_FAIL:-0}" = "1" ]; then '
                'printf "controlled mount failure\\n" >&2; exit 32; fi'
            ),
        )
        cls._write_command_shim(fake_bin / "umount")
        # curl serves a fake InRelease and one Packages.xz listing every
        # package named in the image package lists.
        cls._write_command_shim(
            fake_bin / "curl",
            body=(
                'output=""; url=""; previous=""\n'
                'for argument in "$@"; do\n'
                '  if [ "$previous" = "-o" ]; then output="$argument"; fi\n'
                '  url="$argument"; previous="$argument"\n'
                'done\n'
                'printf "curl %s\\n" "$url" >> "${FAKE_COMMAND_LOG:-/dev/null}"\n'
                'case "$url" in\n'
                '  */InRelease) printf "Origin: Debian\\n" > "$output" ;;\n'
                '  */binary-amd64/Packages.xz) cp "$FAKE_PACKAGE_INDEX" "$output" ;;\n'
                '  *) exit 22 ;;\n'
                'esac'
            ),
        )

    @staticmethod
    def _host_environment(state: Path) -> dict[str, str]:
        os_release = state / "os-release"
        os_release.write_text("ID=debian\nVERSION_CODENAME=trixie\n", encoding="utf-8")
        names: set[str] = set()
        for package_list in (PROJECT_ROOT / "iso" / "config" / "package-lists").glob("*.list.*"):
            for line in package_list.read_text(encoding="utf-8").splitlines():
                name = line.split("#", 1)[0].strip()
                if name:
                    names.add(name)
        index = state / "Packages.xz"
        stanzas = "".join(f"Package: {name}\n\n" for name in sorted(names))
        compressed = subprocess.run(
            ["xz", "-c"], input=stanzas.encode(), capture_output=True, check=True
        ).stdout
        index.write_bytes(compressed)
        return {
            "AEVORA_HOST_OS_RELEASE": str(os_release),
            "AEVORA_MIN_FREE_GB": "0",
            "AEVORA_MIN_FREE_INODES": "0",
            "FAKE_PACKAGE_INDEX": str(index),
        }

    @staticmethod
    def _write_command_shim(path: Path, body: str = "") -> None:
        path.write_text(
            "#!/bin/sh\n"
            + (
                'printf "%s %s\\n" "$(basename "$0")" "$*" >> "$FAKE_COMMAND_LOG"\n'
                if body == ""
                else body + "\n"
            )
            + "exit 0\n",
            encoding="utf-8",
        )
        path.chmod(0o755)


if __name__ == "__main__":
    unittest.main()