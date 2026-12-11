import subprocess
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
AUDIO_FILE = PROJECT_ROOT / "branding" / "aevora-boot-menu.ogg"


class BootAudioIntegrationTests(unittest.TestCase):
    def test_original_boot_audio_is_valid_ogg_and_available_to_preview(self):
        self.assertGreater(AUDIO_FILE.stat().st_size, 1024)
        self.assertEqual(AUDIO_FILE.read_bytes()[:4], b"OggS")
        self.assertEqual(
            AUDIO_FILE.read_bytes(),
            (
                PROJECT_ROOT
                / "artifacts"
                / "mockup-sandbox"
                / "public"
                / "audio"
                / "aevora-boot-menu.ogg"
            ).read_bytes(),
        )

    def test_linux_image_starts_audio_without_making_boot_depend_on_it(self):
        player = PROJECT_ROOT / "scripts" / "play-boot-audio.sh"
        subprocess.run(["bash", "-n", str(player)], check=True)
        player_text = player.read_text(encoding="utf-8")
        self.assertIn("AEVORA_BOOT_AUDIO_ENABLED", player_text)
        self.assertIn("paplay", player_text)
        self.assertIn("exit 0", player_text)

        autostart = (
            PROJECT_ROOT
            / "iso"
            / "config"
            / "includes.chroot"
            / "etc"
            / "xdg"
            / "autostart"
            / "aevora-boot-audio.desktop"
        ).read_text(encoding="utf-8")
        self.assertIn("Exec=/opt/aevora/scripts/play-boot-audio.sh", autostart)

        packages = (
            PROJECT_ROOT / "iso" / "config" / "package-lists" / "aevora.list.chroot"
        ).read_text(encoding="utf-8")
        self.assertIn("pulseaudio-utils", packages.splitlines())

    def test_boot_splash_exposes_audio_playback_and_mute_control(self):
        component = (
            PROJECT_ROOT
            / "artifacts"
            / "mockup-sandbox"
            / "src"
            / "components"
            / "mockups"
            / "aevora-firmware"
            / "BootSplash.tsx"
        ).read_text(encoding="utf-8")
        self.assertIn("aevora-boot-menu.ogg", component)
        self.assertIn("<audio", component)
        self.assertIn("MUTE BOOT AUDIO", component)


if __name__ == "__main__":
    unittest.main()