import importlib.util
import gzip
import hashlib
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load_uri_helper():
    spec = importlib.util.spec_from_file_location(
        "aevora_repo_uri", ROOT / "scripts/set-aevora-repo-uri.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def load_repo_verifier():
    spec = importlib.util.spec_from_file_location(
        "aevora_repo_verifier", ROOT / "scripts/verify-aevora-repo.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class UpdateZipTests(unittest.TestCase):
    def run_extractor(self, archive_path, destination):
        import subprocess

        return subprocess.run(
            [
                "python3",
                str(ROOT / "scripts/extract-aevora-update.py"),
                str(archive_path),
                str(destination),
            ],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_extracts_nested_deb_by_safe_basename(self):
        with tempfile.TemporaryDirectory(prefix="aevora-update-zip-") as temp:
            root = Path(temp)
            archive = root / "update.zip"
            with zipfile.ZipFile(archive, "w") as output:
                output.writestr("release/packages/aevora-shell_9.0.0.1_amd64.deb", b"deb-content")
            destination = root / "packages"
            result = self.run_extractor(archive, destination)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                (destination / "aevora-shell_9.0.0.1_amd64.deb").read_bytes(),
                b"deb-content",
            )

    def test_rejects_path_traversal_and_non_package_files(self):
        cases = {
            "traversal": ("../outside.deb", b"deb"),
            "non-package": ("README.txt", b"not a package"),
        }
        for name, (entry, payload) in cases.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory(prefix="aevora-update-zip-") as temp:
                root = Path(temp)
                archive = root / "update.zip"
                with zipfile.ZipFile(archive, "w") as output:
                    output.writestr(entry, payload)
                result = self.run_extractor(archive, root / "packages")
                self.assertNotEqual(result.returncode, 0)

    def test_rejects_zip_symlinks_and_duplicate_package_names(self):
        with tempfile.TemporaryDirectory(prefix="aevora-update-zip-") as temp:
            root = Path(temp)
            archive = root / "symlink.zip"
            with zipfile.ZipFile(archive, "w") as output:
                link = zipfile.ZipInfo("evil.deb")
                link.create_system = 3
                link.external_attr = (stat.S_IFLNK | 0o777) << 16
                output.writestr(link, "../outside")
            self.assertNotEqual(self.run_extractor(archive, root / "symlink-out").returncode, 0)

            archive = root / "duplicate.zip"
            with zipfile.ZipFile(archive, "w") as output:
                output.writestr("one/aevora_1.0_amd64.deb", b"one")
                output.writestr("two/aevora_1.0_amd64.deb", b"two")
            self.assertNotEqual(self.run_extractor(archive, root / "duplicate-out").returncode, 0)


class RepositoryUriTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.helper = load_uri_helper()

    def test_allows_private_http_and_public_https(self):
        self.assertEqual(
            self.helper.validate_uri("http://10.0.0.7:8080/repo/"),
            "http://10.0.0.7:8080/repo/",
        )
        self.assertEqual(
            self.helper.validate_uri("http://100.100.1.2:8080/repo/"),
            "http://100.100.1.2:8080/repo/",
        )
        self.assertEqual(
            self.helper.validate_uri("https://updates.example.test/repo/"),
            "https://updates.example.test/repo/",
        )

    def test_rejects_public_http_and_unsafe_uri_parts(self):
        for uri in (
            "http://updates.example.test/repo/",
            "http://8.8.8.8/repo/",
            "https://user:password@updates.example.test/repo/",
            "https://updates.example.test/repo/?next=evil",
            "https://updates.example.test/repo",
            "https://updates.example.test/repo/../../etc/",
            "https://updates.example.test/repo/$(id)/",
        ):
            with self.subTest(uri=uri), self.assertRaises(ValueError):
                self.helper.validate_uri(uri)

    def test_changes_only_the_uri_in_the_staged_source(self):
        with tempfile.TemporaryDirectory(prefix="aevora-source-uri-") as temp:
            source = Path(temp) / "aevora.sources"
            source.write_text(
                "Types: deb\n"
                "URIs: http://10.0.0.7:8080/repo/\n"
                "Suites: stable\n"
                "Components: main\n"
                "Architectures: amd64 arm64\n"
                "Signed-By: /usr/share/keyrings/aevora-archive-keyring.gpg\n",
                encoding="utf-8",
            )
            self.helper.configure(
                source,
                "https://updates.example.test/repo/",
                "trixie",
                "/usr/share/keyrings/aevora-archive-keyring.gpg",
            )
            updated = source.read_text(encoding="utf-8")
            self.assertIn("URIs: https://updates.example.test/repo/", updated)
            self.assertIn("Suites: trixie", updated)
            self.assertIn("Signed-By: /usr/share/keyrings/aevora-archive-keyring.gpg", updated)


class ExistingRepositoryIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.verifier = load_repo_verifier()

    def create_repository(self, root, package_content=b"trusted-deb"):
        relative = "pool/main/a/aevora-test/aevora-test_1.0_amd64.deb"
        package = root / relative
        package.parent.mkdir(parents=True)
        package.write_bytes(package_content)
        package_hash = hashlib.sha256(package_content).hexdigest()
        packages = (
            "Package: aevora-test\n"
            "Version: 1.0\n"
            "Architecture: amd64\n"
            f"Filename: {relative}\n"
            f"SHA256: {package_hash}\n\n"
        ).encode()
        index = root / "dists/stable/main/binary-amd64/Packages.gz"
        index.parent.mkdir(parents=True)
        index_payload = gzip.compress(packages, mtime=0)
        index.write_bytes(index_payload)
        index_hash = hashlib.sha256(index_payload).hexdigest()
        release = root.parent / "Release"
        release.write_text(
            f"Origin: Aevora\nSHA256:\n {index_hash} {len(index_payload)} main/binary-amd64/Packages.gz\n",
            encoding="utf-8",
        )
        return package, release

    def test_verifies_existing_package_against_release_and_packages_hashes(self):
        with tempfile.TemporaryDirectory(prefix="aevora-apt-repo-") as temp:
            root = Path(temp) / "repository"
            root.mkdir()
            package, release = self.create_repository(root)
            verified = self.verifier.verify_repository(root, release)
            self.assertEqual(verified, [package])

    def test_rejects_tampered_package_or_unsafe_index_path(self):
        with tempfile.TemporaryDirectory(prefix="aevora-apt-repo-") as temp:
            root = Path(temp) / "repository"
            root.mkdir()
            package, release = self.create_repository(root)
            package.write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "hash does not match"):
                self.verifier.verify_repository(root, release)

        with tempfile.TemporaryDirectory(prefix="aevora-apt-repo-") as temp:
            root = Path(temp) / "repository"
            root.mkdir()
            _, release = self.create_repository(root)
            index = root / "dists/stable/main/binary-amd64/Packages.gz"
            payload = gzip.decompress(index.read_bytes()).replace(
                b"pool/main/a/aevora-test/aevora-test_1.0_amd64.deb",
                b"pool/main/../../outside.deb",
            )
            compressed = gzip.compress(payload, mtime=0)
            index.write_bytes(compressed)
            digest = hashlib.sha256(compressed).hexdigest()
            release.write_text(
                f"Origin: Aevora\nSHA256:\n {digest} {len(compressed)} main/binary-amd64/Packages.gz\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "invalid package record"):
                self.verifier.verify_repository(root, release)


class PublisherSafetyTests(unittest.TestCase):
    def test_publisher_verifies_signature_and_uses_strict_ssh_without_delete(self):
        publisher = (ROOT / "scripts/publish-aevora-update.sh").read_text(encoding="utf-8")
        self.assertIn("gpgv --keyring", publisher)
        self.assertIn("StrictHostKeyChecking=yes", publisher)
        self.assertIn("BatchMode=yes", publisher)
        self.assertIn("mv -Tf", publisher)
        self.assertIn("dpkg --compare-versions", publisher)
        self.assertIn("Previous signed package pool", publisher)
        self.assertIn("verify-aevora-repo.py", publisher)
        self.assertNotIn("rsync -a --delete", publisher)
        self.assertIn("APT package versions come from each .deb", publisher)

    def test_pi_server_is_read_only_and_bound_to_repository_path(self):
        setup = (ROOT / "scripts/setup-aevora-repo-server.sh").read_text(encoding="utf-8")
        self.assertIn("listen 8080", setup)
        self.assertIn("alias ${REPOSITORY_LINK}/", setup)
        self.assertIn("limit_except GET HEAD", setup)
        self.assertIn("Do not port-forward HTTP/8080", setup)


class UpdateCenterPackageTests(unittest.TestCase):
    def test_package_pins_hub_key_and_disallows_downgrades(self):
        package_root = ROOT / "packaging/aevora-update-center"
        control = (package_root / "DEBIAN/control").read_text(encoding="utf-8")
        command = (package_root / "usr/bin/aevora-update-center").read_text(encoding="utf-8")
        checker = (package_root / "usr/libexec/aevora-update-center/check-updates").read_text(encoding="utf-8")
        self.assertIn("Version: 1.0.1", control)
        self.assertIn("B4310D3D3B0707E18D77A16757705B1107FCDACD", command)
        self.assertIn("https://aevora-release-hub.replit.app/api/apt", command)
        self.assertNotIn("--allow-downgrades", command)
        self.assertNotIn("keyring.asc", command)
        self.assertNotIn('source "$CONFIG"', checker)
        self.assertIn("all(.[]; type == \"object\"", checker)

    def test_update_timer_has_filesystem_and_network_sandboxing(self):
        service = (
            ROOT
            / "packaging/aevora-update-center/usr/lib/systemd/system/aevora-update-center-check.service"
        ).read_text(encoding="utf-8")
        self.assertIn("ProtectSystem=strict", service)
        self.assertIn("NoNewPrivileges=true", service)
        self.assertIn("RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6", service)
        self.assertIn("ReadWritePaths=/var/lib/apt/lists /var/cache/apt /var/log/apt", service)
        self.assertIn("TimeoutStartSec=5min", service)


if __name__ == "__main__":
    unittest.main()
