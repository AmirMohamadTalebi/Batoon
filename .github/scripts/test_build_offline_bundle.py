"""Offline checks for the CI-only bundle builder; fixtures are synthetic wheels."""
from base64 import urlsafe_b64encode
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from build_offline_bundle import (
    LOCK, inspect_wheel, load_locked_wheels, main, parse_lock, validate_targets, write_bundle, zip_bundle,
)
from test_release_artifact_identity import BETA, LICENSE, METADATA, PACKAGE, WHEEL_NAME, wheel_data


LICENSE_FIXTURE = b"Synthetic fixture, not the distribution license.\n"


def data_for(name, version="1.0", requirements=(), supported=">=3.11", tag="py3-none-any", *,
             license_expression="LicenseRef-Batoon-Use-1.0", license_bytes=LICENSE_FIXTURE,
             record="valid"):
    data = BytesIO()
    folder = f"{name}-{version}.dist-info"
    metadata = f"Name: {name}\nVersion: {version}\nRequires-Python: {supported}\n"
    metadata += "".join(f"Requires-Dist: {item}\n" for item in requirements)
    files = {}
    if name == "batoon":
        if license_expression is not None:
            metadata += f"License-Expression: {license_expression}\nLicense-File: LICENSE\n"
        if license_bytes is not None:
            files[folder + "/licenses/LICENSE"] = license_bytes
    files[folder + "/METADATA"] = metadata.encode("utf-8")
    files[folder + "/WHEEL"] = f"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: {tag}\n".encode("ascii")
    manifest = folder + "/RECORD"
    if record == "valid":
        rows = []
        for filename, payload in files.items():
            digest = urlsafe_b64encode(sha256(payload).digest()).decode("ascii").rstrip("=")
            rows.append(f"{filename},sha256={digest},{len(payload)}\n")
        files[manifest] = ("".join(rows) + f"{manifest},,\n").encode("ascii")
    elif record == "empty":
        files[manifest] = b""
    elif record == "directory":
        files[manifest + "/"] = b""
    with ZipFile(data, "w") as wheel:
        for filename, payload in files.items():
            wheel.writestr(filename, payload)
    return f"{name}-{version}-{tag}.whl", data.getvalue()


def wheel(*args, **kwargs):
    return inspect_wheel(*data_for(*args, **kwargs))


class OfflineBundleTests(unittest.TestCase):
    def test_zip_contains_only_pinned_wheels_commands_and_matching_hashes(self):
        root = wheel("batoon", requirements=("sample>=1",))
        package = wheel("sample")
        with ZipFile(BytesIO(zip_bundle([root, package]))) as bundle:
            entries = set(bundle.namelist())
            self.assertEqual(entries, {"LICENSE", "README-offline.txt", "requirements-offline.txt", "SHA256SUMS",
                                       f"wheelhouse/{root.filename}", f"wheelhouse/{package.filename}"})
            self.assertEqual(bundle.read("LICENSE"), LICENSE_FIXTURE)
            readme = bundle.read("README-offline.txt").decode("utf-8")
            self.assertIn("Linux or Windows, x86-64 only", readme)
            self.assertIn("راهنمای فارسی نصب آفلاین", readme)
            self.assertIn("امضای دیجیتال نیست", readme)
            self.assertIn(
                rf"(Get-FileHash -Algorithm SHA256 -LiteralPath '.\batoon-{root.version}-offline.zip').Hash",
                readme)
            self.assertIn(f"sha256sum -- 'batoon-{root.version}-offline.zip'", readme)
            self.assertIn("Compare all 64 hexadecimal digits (case does not matter)", readme)
            self.assertIn("اگر هش ندارید، یکسان نیست یا فرمان خطا داد، ادامه ندهید.", readme)
            self.assertIn("--no-index --only-binary=:all: --require-hashes", readme)
            self.assertEqual(readme.count("-I -m batoon doctor --environment-only"), 2)
            self.assertEqual(readme.count("-I -m batoon --version"), 2)
            self.assertEqual(readme.count("-I -m pip --isolated install"), 2)
            self.assertEqual(readme.count("-I -m venv .venv"), 2)
            self.assertIn(
                "& '.\\.venv\\Scripts\\python.exe' -I -m batoon init offline-bot --with-test\n"
                "Set-Location offline-bot\n"
                "& '..\\.venv\\Scripts\\python.exe' -E -m unittest -v test_bot", readme)
            self.assertIn(
                "./.venv/bin/python -I -m batoon init offline-bot --with-test\n"
                "cd offline-bot\n"
                "../.venv/bin/python -E -m unittest -v test_bot", readme)
            self.assertIn("نه اینکه اتصال به بله بررسی شده است", readme)
            reqs = bundle.read("requirements-offline.txt").decode().splitlines()
            for item in (root, package):
                self.assertIn(f"{item.name}=={item.version} --hash=sha256:{item.digest}", reqs)
                self.assertEqual(bundle.read(f"wheelhouse/{item.filename}"), item.data)
            sums = dict(line.split("  ")[::-1] for line in bundle.read("SHA256SUMS").decode().splitlines())
            self.assertEqual(sums.keys(), entries - {"SHA256SUMS"})
            for filename, digest in sums.items():
                self.assertEqual(digest, sha256(bundle.read(filename)).hexdigest())

    def test_zip_uses_stable_metadata_for_identical_wheel_inputs(self):
        root = wheel("batoon", requirements=("sample>=1",))
        dependency = wheel("sample")
        packed = zip_bundle([root, dependency])
        self.assertEqual(packed, zip_bundle([dependency, root]))
        with ZipFile(BytesIO(packed)) as bundle:
            for entry in bundle.infolist():
                with self.subTest(entry=entry.filename):
                    self.assertEqual(entry.date_time, (1980, 1, 1, 0, 0, 0))
                    self.assertEqual(entry.create_system, 3)
                    self.assertEqual(entry.external_attr >> 16, stat.S_IFREG | 0o644)
                    self.assertEqual(entry.compress_type, ZIP_DEFLATED)

    def test_invalid_output_directory_stops_before_verifying_or_fetching_wheels(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            missing_parent = root / "synthetic-private-missing"
            file_parent = root / "synthetic-private-file"
            file_parent.write_bytes(b"keep")
            for parent in (missing_parent, file_parent):
                with self.subTest(kind=parent.name), redirect_stderr(StringIO()) as stderr, patch(
                    "build_offline_bundle.require_regular_wheel", side_effect=AssertionError("read input"),
                ), patch("build_offline_bundle.load_locked_wheels", side_effect=AssertionError("fetch wheels")):
                    self.assertEqual(main(["input.whl", "--output", str(parent / "offline.zip")]), 1)
                    self.assertIn("Choose an existing directory for the output ZIP.", stderr.getvalue())
                    self.assertNotIn("synthetic-private", stderr.getvalue())
            self.assertFalse(missing_parent.exists())
            self.assertEqual(file_parent.read_bytes(), b"keep")

    def test_interrupted_local_write_cleans_partial_zip_without_replacing_existing(self):
        real_open = Path.open

        @contextmanager
        def interrupt_during_write(path, mode):
            with real_open(path, mode) as stream:
                class InterruptedWriter:
                    def write(self, contents):
                        stream.write(contents[:2])
                        raise KeyboardInterrupt

                yield InterruptedWriter()

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "offline.zip"
            with patch.object(Path, "open", new=interrupt_during_write), self.assertRaises(KeyboardInterrupt):
                write_bundle(target, b"synthetic package")
            self.assertFalse(target.exists())
            write_bundle(target, b"existing package")
            with self.assertRaises(FileExistsError):
                write_bundle(target, b"do not replace")
            self.assertEqual(target.read_bytes(), b"existing package")

    def test_incomplete_zip_cleanup_failure_preserves_interruption(self):
        real_open = Path.open
        @contextmanager
        def interrupted(path, mode):
            with real_open(path, mode) as stream:
                class Writer:
                    def write(self, contents):
                        stream.write(contents[:2])
                        raise KeyboardInterrupt
                yield Writer()
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "offline.zip"
            with (patch.object(Path, "open", new=interrupted),
                  patch.object(Path, "unlink", side_effect=PermissionError("synthetic-private-cleanup")),
                  self.assertRaises(KeyboardInterrupt) as caught):
                write_bundle(target, b"synthetic bundle")
            self.assertEqual(caught.exception.__notes__, ["Could not remove the incomplete offline ZIP file."])
            self.assertIsNone(caught.exception.__context__)
            self.assertEqual(target.read_bytes(), b"sy")

    def test_requires_exact_license_expression_file_and_bytes_only_for_batoon(self):
        for expression in (None, "MIT", "LicenseRef-Batoon-Use-1.0 OR MIT"):
            with self.subTest(expression=expression), self.assertRaisesRegex(ValueError, "license expression"):
                wheel("batoon", license_expression=expression)
        with self.assertRaisesRegex(ValueError, "regular dist-info license"):
            wheel("batoon", license_bytes=None)
        with self.assertRaisesRegex(ValueError, "tracked LICENSE"):
            inspect_wheel(*data_for("batoon", license_bytes=b"other"), expected_license=LICENSE_FIXTURE)
        self.assertIsNone(wheel("sample").license_bytes)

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
        with tempfile.TemporaryDirectory(prefix="synthetic-private-wheel-cache-") as directory, patch(
            "build_offline_bundle.build_opener", side_effect=AssertionError("no network")
        ):
            root = Path(directory)
            expected = root / filename
            (root / "unrelated-private-file.txt").write_text("synthetic only", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing") as missing:
                load_locked_wheels(locks, root)
            expected.write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "SHA-256") as mismatched:
                load_locked_wheels(locks, root)
            with (patch.object(Path, "read_bytes", side_effect=PermissionError("synthetic-private-read")),
                  self.assertRaisesRegex(ValueError, "Could not read") as unreadable):
                load_locked_wheels(locks, root)
            for problem in (missing, mismatched, unreadable):
                self.assertIn(filename, str(problem.exception))
                self.assertNotIn("synthetic-private", str(problem.exception))
                self.assertIsNone(problem.exception.__context__)
            expected.write_bytes(data)
            self.assertEqual([item.filename for item in load_locked_wheels(locks, root)], [filename])


class OfflineWheelInventoryTests(unittest.TestCase):
    @staticmethod
    def candidate(add=(), replace=None):
        filename, raw = data_for("sample")
        edited = BytesIO()
        with ZipFile(BytesIO(raw)) as original, ZipFile(edited, "w") as patch_archive:
            for name in original.namelist():
                data = original.read(name)
                if replace is not None:
                    name, data = replace(name, data)
                patch_archive.writestr(name, data)
            for member, data in add:
                patch_archive.writestr(member, data)
        return filename, edited.getvalue()

    def test_accepts_normal_members_without_unpacking(self):
        normal = self.candidate(add=(("sample/", b""), ("sample/main.py", b"# fixture")))
        self.assertEqual(inspect_wheel(*normal).name, "sample")

    def test_candidate_dependency_metadata_must_match_source_even_if_pins_could_install(self):
        matching = b"Requires-Dist: HTTPX<1,>=0.28\n"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "batoon").mkdir()
            for name, contents in PACKAGE.items():
                (root / name).write_bytes(contents)
            (root / "LICENSE").write_bytes(LICENSE)
            (root / "pyproject.toml").write_text(
                f'[project]\nname = "batoon"\nversion = "{BETA}"\nrequires-python = ">=3.11"\n'
                'dependencies = ["httpx>=0.28,<1"]\n', encoding="utf-8",
            )
            candidate = root / WHEEL_NAME
            target = root / "offline.zip"
            argv = [str(candidate), "--output", str(target)]
            with patch("build_offline_bundle.ROOT", root):
                for headers in (
                    b"Requires-Dist: httpx>=0.28\n",
                    matching + matching,
                    b"Requires-Dist: httpx>=0.28,<1; python_version < '3.13'\n",
                    matching + b"Dynamic: Requires-Dist\n",
                ):
                    candidate.write_bytes(wheel_data(metadata=METADATA + headers))
                    with (self.subTest(headers=headers), redirect_stderr(StringIO()) as stderr,
                          patch("build_offline_bundle.load_locked_wheels", side_effect=AssertionError("fetch wheels"))):
                        self.assertEqual(main(argv), 1)
                        self.assertIn("direct dependencies", stderr.getvalue())
                        self.assertFalse(target.exists())
                candidate.write_bytes(wheel_data(metadata=METADATA + matching))
                with (redirect_stdout(StringIO()), patch("build_offline_bundle.load_locked_wheels",
                                                        return_value=[wheel("httpx", version="0.29")])):
                    self.assertEqual(main(argv), 0)
                self.assertTrue(target.is_file())

    def test_member_aliases_and_file_directory_collisions_fail_closed(self):
        for pair in (("sample/Data.py", "sample/data.py"), ("sample", "sample/data.py"),
                     ("Sample/f.txt", "sample/g.txt"), ("sample/café.py", "sample/cafe\u0301.py")):
            with self.subTest(pair=pair), self.assertRaisesRegex(ValueError, "collide"):
                inspect_wheel(*self.candidate(add=tuple((name, b"# fixture") for name in pair)))

    def test_does_not_accept_nonregular_or_invalid_platform_names(self):
        link = ZipInfo("sample/example-link")
        link.create_system = 3
        link.external_attr = stat.S_IFLNK << 16
        for name in ("sample/../sibling.py", "sample/CONFIG.json:", "sample/aux.txt", "sample/space ", link):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "unsafe path or nonregular"):
                inspect_wheel(*self.candidate(add=((name, b"synthetic metadata fixture"),)))

    def test_dependency_must_have_a_nonempty_regular_install_record(self):
        for record in ("missing", "empty", "directory"):
            with self.subTest(record=record), self.assertRaisesRegex(ValueError, "regular RECORD"):
                inspect_wheel(*data_for("sample", record=record))

    def test_metadata_location_and_identity_headers_must_be_unambiguous(self):
        with self.assertRaisesRegex(ValueError, "dist-info directory"):
            inspect_wheel(*self.candidate(replace=lambda name, data: (name.replace("sample-1.0", "other-1.0"), data)))
        for header in (b"Name: other\n", b"Version: 9.0\n", b"Requires-Python: <3\n"):
            with self.subTest(header=header), self.assertRaisesRegex(ValueError, "unambiguous headers"):
                inspect_wheel(*self.candidate(replace=lambda name, data: (
                    name, data + header if name.endswith("/METADATA") else data,
                )))
        with self.assertRaisesRegex(ValueError, "universal pure-Python filename"):
            inspect_wheel(*self.candidate(replace=lambda name, data: (
                name, data + b"Root-Is-Purelib: false\n" if name.endswith("/WHEEL") else data,
            )))

    def test_lock_url_requires_unambiguous_package_path(self):
        filename = "sample-1.0-py3-none-any.whl"
        for parent in ("../", "abc//", "%2F/", "abc/./"):
            with self.subTest(parent=parent), self.assertRaisesRegex(ValueError, "PyPI wheels"):
                parse_lock(f"{filename} {'0' * 64} https://files.pythonhosted.org/packages/{parent}{filename}")
