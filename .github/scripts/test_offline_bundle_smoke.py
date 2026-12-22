"""Offline smoke safety checks, without fetching or installing test packages."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile, ZipInfo

from build_offline_bundle import LockedWheel, zip_bundle
from offline_bundle_smoke import NETWORK_GUARD, verify_bundle
from test_build_offline_bundle import wheel


class OfflineBundleSmokeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.batoon = wheel("batoon", requirements=("sample==1.0",))
        self.sample = wheel("sample")
        self.wheel_path = self.root / self.batoon.filename
        self.wheel_path.write_bytes(self.batoon.data)
        self.locks = [LockedWheel(self.sample.filename, self.sample.digest, "unused")]
        self.archive = self.root / "batoon.zip"
        with ZipFile(BytesIO(zip_bundle([self.batoon, self.sample]))) as original:
            self.bundle = {path: original.read(path) for path in original.namelist()}

    def check(self, files, *, extra=None, digest=None):
        with ZipFile(self.archive, "w") as archive:
            for name, content in files.items():
                if isinstance(extra, ZipInfo) and extra.filename == name:
                    archive.writestr(extra, content)
                else:
                    archive.writestr(name, content)
            if isinstance(extra, str):
                archive.writestr(extra, b"not expected")
        outer = sha256(self.archive.read_bytes()).hexdigest() if digest is None else digest
        return verify_bundle(self.archive, outer, self.wheel_path, self.locks)

    @staticmethod
    def recalculate_manifest(files):
        hashes = "".join(
            f"{sha256(contents).hexdigest()}  {name}\n"
            for name, contents in sorted(files.items()) if name != "SHA256SUMS"
        )
        return {**files, "SHA256SUMS": hashes.encode("ascii")}

    def test_accepts_clean_zip_but_rejects_outer_digest_and_inventory_changes(self):
        self.assertEqual(self.check(self.bundle), {k: v for k, v in self.bundle.items() if k != "SHA256SUMS"})
        with self.assertRaisesRegex(ValueError, "ZIP SHA-256"):
            self.check(self.bundle, digest="0" * 64)
        with self.assertRaisesRegex(ValueError, "permitted regular"):
            self.check(self.bundle, extra="../outside.txt")
        link = ZipInfo("README-offline.txt")
        link.create_system = 3
        link.external_attr = stat.S_IFLNK << 16
        with self.assertRaisesRegex(ValueError, "permitted regular"):
            self.check(self.bundle, extra=link)

    def test_rejects_changed_internal_hash_exact_runtime_wheel_or_requirements(self):
        changed = {**self.bundle, f"wheelhouse/{self.sample.filename}": b"tampered"}
        with self.assertRaisesRegex(ValueError, "internal SHA256SUMS"):
            self.check(changed)
        with self.assertRaisesRegex(ValueError, "runtime lock"):
            self.check(self.recalculate_manifest(changed))
        wrong_requirements = {**self.bundle, "requirements-offline.txt": b"--index-url https://example.invalid/"}
        with self.assertRaisesRegex(ValueError, "exact expected wheel pins"):
            self.check(self.recalculate_manifest(wrong_requirements))

    def test_audit_guard_allows_local_hostname_without_exposing_it(self):
        probe = "import socket; assert socket.gethostname()"
        result = subprocess.run([sys.executable, "-I", "-c", NETWORK_GUARD + probe],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")

    def test_audit_guard_rejects_socket_dns_and_child_before_any_operation(self):
        for probe in (
            "import socket; socket.socket()",
            "import socket; socket.getaddrinfo('offline.example', 443)",
            "import subprocess, sys; subprocess.run([sys.executable, '-V'])",
        ):
            with self.subTest(probe=probe):
                result = subprocess.run([sys.executable, "-I", "-c", NETWORK_GUARD + probe],
                                        capture_output=True, text=True, timeout=10)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Network and child processes are disabled", result.stderr)
