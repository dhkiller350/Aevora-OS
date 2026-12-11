"""Offline checks for the experimental, non-installing eggs desktop path."""

from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/stage-eggs-desktop.sh"
SERVICE = ROOT / "scripts/eggs-assets/aevora-eggs-preview.service"
AUTOSTART = ROOT / "scripts/eggs-assets/aevora-eggs-browser.desktop"
DOC = ROOT / "docs/penguins-eggs.md"


class EggsDesktopChecks(unittest.TestCase):
    def test_shell_syntax_and_invalid_option_never_apply(self):
        subprocess.run(["bash", "-n", str(SCRIPT)], check=True)
        result = subprocess.run(
            ["bash", str(SCRIPT), "--unknown"], capture_output=True, text=True, check=False
        )
        self.assertEqual(result.returncode, 64)
        self.assertIn("Usage:", result.stderr)

    def test_staging_guards_and_isolated_browser_service(self):
        script = SCRIPT.read_text(encoding="utf-8")
        self.assertIn('"$MODE" == --apply', script)
        self.assertIn('"$EUID" -eq 0', script)
        self.assertIn('VERSION_CODENAME:-}" == trixie', script)
        self.assertIn("boot=live", script)
        self.assertIn('[[ ! -e "$path" && ! -L "$path" ]]', script)
        self.assertIn("chown -R root:root /opt/aevora", script)
        service = SERVICE.read_text(encoding="utf-8")
        self.assertIn("DynamicUser=yes", service)
        self.assertIn("--bind 127.0.0.1", service)
        self.assertNotIn("User=aevora", service)
        self.assertIn("http://127.0.0.1:4173/apps/desktop/index.html", AUTOSTART.read_text())

    def test_documented_scope_and_authentic_assets(self):
        for path in (
            ROOT / "apps/desktop/index.html",
            ROOT / "apps/registry.json",
            ROOT / "branding/aevora-home-wallpaper.png",
            ROOT / "branding/aevora-lock-wallpaper.png",
        ):
            self.assertTrue(path.is_file(), path)
        doc = DOC.read_text(encoding="utf-8")
        self.assertIn("sudo eggs remaster", doc)
        self.assertIn("not", doc.lower())
        self.assertIn("penguins-eggs/blob/master/DOCS/2-user-manual/2-commands.md", doc)


if __name__ == "__main__":
    unittest.main()