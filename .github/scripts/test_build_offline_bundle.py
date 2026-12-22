"""Offline checks for the CI-only bundle builder; fixtures are synthetic wheels."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from build_offline_bundle import (
    LOCK, load_locked_wheels, inspect_wheel, parse_lock, validate_targets, zip_bundle,
)


def data_for(name, version="1.0", requirements=(), supported=">=3.11", tag="py3-none-any"):
    data = BytesIO()
    with ZipFile(data, "w") as wheel:
        folder = f"{name}-{version}.dist-info"
        metadata = f"Name: {name}\nVersion: {version}\nRequires-Python: {supported}\n"
        metadata += "".join(f"Requires-Dist: {item}\n" for item in requirements)
        wheel.writestr(folder + "/METADATA", metadata)
        wheel.writestr(folder + "/WHEEL", f"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: {tag}\n")
    return f"{name}-{version}-{tag}.whl", data.getvalue()


def wheel(*args, **kwargs):
    return inspect_wheel(*data_for(*args, **kwargs))


class OfflineBundleTests(unittest.TestCase):
    def test_zip_contains_only_pinned_wheels_commands_and_matching_hashes(self):
        root = wheel("batoon", requirements=("sample>=1",))
        package = wheel("sample")
        with ZipFile(BytesIO(zip_bundle([root, package]))) as bundle:
            entries = set(bundle.namelist())
            self.assertEqual(entries, {"README-offline.txt", "requirements-offline.txt", "SHA256SUMS",
                                       f"wheelhouse/{root.filename}", f"wheelhouse/{package.filename}"})
            readme = bundle.read("README-offline.txt").decode()
            self.assertIn("--no-index --only-binary=:all: --require-hashes", readme)
            reqs = bundle.read("requirements-offline.txt").decode().splitlines()
            for item in (root, package):
                self.assertIn(f"{item.name}=={item.version} --hash=sha256:{item.digest}", reqs)
                self.assertEqual(bundle.read(f"wheelhouse/{item.filename}"), item.data)
            sums = dict(line.split("  ")[::-1] for line in bundle.read("SHA256SUMS").decode().splitlines())
            self.assertEqual(sums.keys(), entries - {"SHA256SUMS"})
            for filename, digest in sums.items():
                self.assertEqual(digest, sha256(bundle.read(filename)).hexdigest())

    def test_matrix_detects_linux_windows_and_minor_specific_missing_dependencies(self):
        for marker, target in (
            ("sys_platform == 'win32'", "Windows Python 3.11"),
            ("sys_platform == 'linux'", "Linux Python 3.11"),
            ("python_version == '3.13'", "Linux Python 3.13"),
        ):
            with self.subTest(marker=marker), self.assertRaisesRegex(ValueError, target):
                validate_targets([wheel("batoon", requirements=(f"sample; {marker}",))])
        validate_targets([wheel("batoon", requirements=("optional; extra == 'extra'",))])

    def test_rejects_missing_constraints_and_is_not_a_union_of_incompatible_platforms(self):
        linux = wheel("batoon", requirements=("sample; sys_platform == 'linux'",))
        with self.assertRaisesRegex(ValueError, "same runtime wheel set"):
            validate_targets([linux, wheel("sample")])
        for dep in ("sample>=2", "sample @ https://example.invalid/sample.whl", "sample[extra]"):
            with self.subTest(requirement=dep), self.assertRaises(ValueError):
                validate_targets([wheel("batoon", requirements=(dep,)), wheel("sample")])
        with self.assertRaisesRegex(ValueError, "Python 3.11"):
            validate_targets([wheel("batoon", supported=">=3.12")])
        with self.assertRaisesRegex(ValueError, "Python 3.13"):
            validate_targets([wheel("batoon", supported=">=3.11,<=3.13")])
        with self.assertRaisesRegex(ValueError, "more specific target matrix"):
            validate_targets([wheel("batoon", requirements=("sample; python_full_version > '3.12.1'",))])
        with self.assertRaisesRegex(ValueError, "one wheel"):
            validate_targets([wheel("batoon"), wheel("batoon")])
        with self.assertRaisesRegex(ValueError, "universal"):
            wheel("sample", tag="cp312-cp312-win_amd64")

    def test_lock_allows_only_hash_pinned_public_file_host(self):
        for url in ("http://files.pythonhosted.org/packages/sample-1.0-py3-none-any.whl",
                    "https://files.pythonhosted.org@other.invalid/packages/sample-1.0-py3-none-any.whl",
                    "https://files.pythonhosted.org/packages/sample-1.0-py3-none-any.whl?key=bad"):
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "public|PyPI"):
                parse_lock(f"sample-1.0-py3-none-any.whl {'0'*64} {url}")
        self.assertEqual(len(parse_lock(LOCK.read_text(encoding="utf-8"))), 7)

    def test_local_cache_uses_only_locked_names_and_checks_sha_without_network(self):
        filename, data = data_for("sample")
        digest = sha256(data).hexdigest()
        locks = parse_lock(f"{filename} {digest} https://files.pythonhosted.org/packages/{filename}")
        with tempfile.TemporaryDirectory() as directory, patch(
            "build_offline_bundle.build_opener", side_effect=AssertionError("no network")
        ):
            root = Path(directory)
            expected = root / filename
            (root / "unrelated-private-file.txt").write_text("synthetic only", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing"):
                load_locked_wheels(locks, root)
            expected.write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                load_locked_wheels(locks, root)
            expected.write_bytes(data)
            self.assertEqual([item.filename for item in load_locked_wheels(locks, root)], [filename])
