"""Synthetic, deferred fixtures for exact candidate identity before installation."""
from base64 import urlsafe_b64encode
import csv
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from zipfile import ZipFile

from sdist_smoke import SOURCE_ROOT_FILES, regular_files, verify_sdist
from wheel_smoke import require_installed_unittest_report, select_wheel, verify_wheel_artifact


BETA = "1.0.0b1"
WHEEL_NAME = f"batoon-{BETA}-py3-none-any.whl"
LICENSE = b"Synthetic release fixture only.\n"
METADATA = (
    b"Metadata-Version: 2.4\nName: batoon\nVersion: 1.0.0b1\nRequires-Python: >=3.11\n"
    b"License-Expression: LicenseRef-Batoon-Use-1.0\nLicense-File: LICENSE\n"
)
LAYOUT = b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
PACKAGE = {"batoon/__init__.py": b"# tracked fixture\n", "batoon/__main__.py": b"# CLI fixture\n",
           "batoon/py.typed": b""}


def wheel_data(*, metadata=METADATA, layout=LAYOUT, directory=f"batoon-{BETA}.dist-info", extra=(),
               package=None, edit_record=None):
    payloads = {**(PACKAGE if package is None else package), f"{directory}/METADATA": metadata,
                f"{directory}/WHEEL": layout, f"{directory}/licenses/LICENSE": LICENSE, **dict(extra)}
    record_path = f"{directory}/RECORD"
    rows = [
        (name, "sha256=" + urlsafe_b64encode(sha256(data).digest()).decode("ascii").rstrip("="), str(len(data)))
        for name, data in payloads.items()
    ] + [(record_path, "", "")]
    record = StringIO(newline="")
    csv.writer(record).writerows(rows if edit_record is None else edit_record(rows))
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        for name, value in payloads.items():
            archive.writestr(name, value)
        archive.writestr(record_path, record.getvalue().encode("utf-8"))
    return stream.getvalue()


def source_data(root, *, metadata=METADATA, egg_metadata=None):
    files = {path: path.encode() for path in SOURCE_ROOT_FILES | {
        "batoon/__main__.py", "batoon/py.typed", "tests/guide_fixture.py", "tests/fixtures/guide_examples.json",
        "tests/test_cli.py", "tests/typing/consumer.py",
    }}
    files["LICENSE"] = LICENSE
    tracked = {name: sha256(value).digest() for name, value in files.items()}
    files["PKG-INFO"] = metadata
    if egg_metadata is not None:
        files["batoon.egg-info/PKG-INFO"] = egg_metadata
    data = BytesIO()
    with tarfile.open(fileobj=data, mode="w") as archive:
        for name, content in files.items():
            member = tarfile.TarInfo(f"{root}/{name}")
            member.size = len(content)
            archive.addfile(member, BytesIO(content))
    data.seek(0)
    return data, tracked


class ReleaseArtifactIdentityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name)
        (self.source / "batoon").mkdir()
        for name, content in PACKAGE.items():
            (self.source / name).write_bytes(content)

    def verify_wheel(self, filename, data, license_bytes=LICENSE):
        verify_wheel_artifact(filename, data, BETA, license_bytes, ">=3.11", source_root=self.source)

    def test_installed_suite_requires_one_nonempty_runner_report_and_preserves_diagnostics(self):
        def report(status, stdout, stderr, *, count=None):
            completed = subprocess.CompletedProcess(["unittest"], status, stdout, stderr)
            with redirect_stdout(StringIO()) as output, redirect_stderr(StringIO()) as errors:
                try:
                    require_installed_unittest_report(completed, expected_count=count)
                finally:
                    self.assertEqual(output.getvalue(), stdout)
                    self.assertEqual(errors.getvalue(), stderr)

        report(0, "", "Ran 25 tests in 0.125s\n\nOK (skipped=2)\n")
        report(0, "test output\n", "Ran 1 test in 0.001s\n\nOK\n", count=1)
        for stdout, stderr in (
            ("Ran 25 tests in 0.125s\n", "Ran 0 tests in 0.000s\n\nOK\n"),
            ("Ran 25 tests in 0.125s\n", ""),
            ("", "Ran 1 test in 0.001s\nRan 2 tests in 0.002s\nOK\n"),
        ):
            with self.subTest(stderr=stderr), self.assertRaisesRegex(ValueError, "nonempty suite"):
                report(0, stdout, stderr)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            report(0, "", "Ran 2 tests in 0.001s\n\nOK\n", count=1)
        with self.assertRaises(subprocess.CalledProcessError):
            report(1, "test output\n", "FAIL: synthetic failure\nRan 1 test in 0.001s\n")

    def test_exact_canonical_beta_wheel_and_sdist_pass_static_identity(self):
        self.verify_wheel(WHEEL_NAME, wheel_data())
        root = f"batoon-{BETA}"
        data, tracked = source_data(root, egg_metadata=METADATA)
        with tarfile.open(fileobj=data) as archive:
            self.assertEqual(verify_sdist(archive, root, tracked, expected_version=BETA, expected_python=">=3.11"),
                             len(tracked))

    def test_wrong_wheel_filename_metadata_and_layout_fail_before_install(self):
        variants = (
            ("batoon-1.0.0-py3-none-any.whl", wheel_data(), "filename"),
            (WHEEL_NAME, wheel_data(directory="batoon-1.0.0.dist-info"), "dist-info"),
            (WHEEL_NAME, wheel_data(metadata=METADATA.replace(b"1.0.0b1", b"1.0.0")), "metadata identity"),
            (WHEEL_NAME, wheel_data(metadata=METADATA + b"Name: other\n"), "metadata identity"),
            (WHEEL_NAME, wheel_data(metadata=METADATA + b"Requires-Python: <3\n"), "metadata identity"),
            (WHEEL_NAME, wheel_data(layout=LAYOUT + b"Root-Is-Purelib: false\n"), "metadata identity"),
            (WHEEL_NAME, wheel_data(extra=(("batoon/ONE.py", b"fixture"), ("batoon/one.py", b"fixture"))),
             "collide"),
            (WHEEL_NAME, wheel_data(extra=(("batoon/../outside.py", b"fixture"),)), "unsafe path"),
        )
        for filename, data, detail in variants:
            with self.subTest(detail=detail), self.assertRaisesRegex(ValueError, detail):
                self.verify_wheel(filename, data)
        with self.assertRaisesRegex(ValueError, "tracked LICENSE"):
            self.verify_wheel(WHEEL_NAME, wheel_data(), b"different license")

    def test_same_version_and_self_consistent_record_cannot_hide_replaced_source(self):
        replacement = {**PACKAGE, "batoon/__main__.py": b"# stale CLI fixture\n"}
        with self.assertRaisesRegex(ValueError, "exact source tree"):
            self.verify_wheel(WHEEL_NAME, wheel_data(package=replacement))
        with self.assertRaisesRegex(ValueError, "payload.*inventory"):
            self.verify_wheel(WHEEL_NAME, wheel_data(extra=(("untracked-module.py", b"# fixture"),)))

    def test_wheel_record_must_name_all_files_once_and_match_their_bytes(self):
        cases = (
            (lambda rows: rows[1:], "complete archive inventory"),
            (lambda rows: rows + [rows[0]], "duplicate member paths"),
            (lambda rows: [(rows[0][0], rows[0][1], "0"), *rows[1:]], "digest or size"),
        )
        for mutate, error in cases:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                self.verify_wheel(WHEEL_NAME, wheel_data(edit_record=mutate))

    def test_select_does_not_accept_stale_candidate_before_metadata_probe(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            wrong = path / "batoon-1.0.0-py3-none-any.whl"
            wrong.touch()
            with self.assertRaisesRegex(ValueError, "exact regular"):
                select_wheel(path, BETA)
            correct = path / WHEEL_NAME
            wrong.rename(correct)
            self.assertEqual(select_wheel(path, BETA), correct)

    def test_sdist_rejects_stale_root_identity_and_optional_egg_info_conflicts(self):
        for root, metadata, egg_metadata, message in (
            ("batoon-1.0.0", METADATA, None, "sdist root"),
            (f"batoon-{BETA}", METADATA.replace(b"1.0.0b1", b"1.0.0"), None, "metadata identity"),
            (f"batoon-{BETA}", METADATA, METADATA + b"Version: 1.0.0\n", "metadata identity"),
            (f"batoon-{BETA}", METADATA, METADATA.replace(b"LicenseRef-Batoon-Use-1.0", b"MIT"),
             "exact Batoon license"),
        ):
            data, tracked = source_data(root, metadata=metadata, egg_metadata=egg_metadata)
            with self.subTest(message=message), tarfile.open(fileobj=data) as archive:
                with self.assertRaisesRegex(ValueError, message):
                    verify_sdist(archive, root, tracked, expected_version=BETA, expected_python=">=3.11")

    def test_tracked_export_rejects_ambiguous_source_paths_before_extracting(self):
        stream = BytesIO()
        with tarfile.open(fileobj=stream, mode="w") as archive:
            for name in ("docs/ReadMe.md", "docs/README.md"):
                archive.addfile(tarfile.TarInfo(name))
        stream.seek(0)
        with tarfile.open(fileobj=stream) as archive, self.assertRaisesRegex(ValueError, "collide"):
            regular_files(archive)


    @unittest.skipUnless(sys.platform.startswith("linux") and all(
        shutil.which(tool) for tool in ("bash", "sed", "sha256sum")
    ), "Hosted rehearsal verification uses Bash and GNU tools on Linux.")
    def test_rehearsal_manifest_requires_the_retained_zip_receipt(self):
        workflow = (Path(__file__).resolve().parents[1] / "workflows" / "publish-pypi.yml").read_text(
            encoding="utf-8")
        receipt = workflow[workflow.index("          zip_sha="):
                           workflow.index("          # Copy only the exact verified files")]
        manifest = workflow[workflow.index('          (\n            cd "$handoff"'):
                            workflow.index("          {\n            printf 'sdist=")]
        script = '''set -euo pipefail
zip_receipt=$1
handoff=$2
sdist_name=fixture.tar.gz
wheel_name=fixture.whl
zip_name=fixture-offline.zip
''' + receipt + manifest
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = root / "offline-smoke.log"
            handoff = root / "verified files"
            handoff.mkdir()
            (handoff / "fixture.tar.gz").write_bytes(b"synthetic sdist")
            (handoff / "fixture.whl").write_bytes(b"synthetic wheel")
            zip_file = handoff / "fixture-offline.zip"
            verified = b"synthetic smoke-verified ZIP payload"
            digest = sha256(verified).hexdigest()
            receipt_line = f"Retained verified offline ZIP SHA-256: {digest}\n"
            cases = (
                ("exact staged bytes", receipt_line, verified, True),
                ("changed staged bytes", receipt_line, b"synthetic different ZIP payload", False),
                ("missing retained receipt", f"Verified offline ZIP SHA-256: {digest}\n", verified, False),
                ("duplicate retained receipt", receipt_line * 2, verified, False),
            )
            for label, reported, payload, expected in cases:
                with self.subTest(label=label):
                    zip_file.write_bytes(payload)
                    log.write_text(reported, encoding="utf-8")
                    result = subprocess.run(
                        ["bash", "--noprofile", "--norc", "-c", script, "rehearsal-fixture",
                         str(log), str(handoff)],
                        capture_output=True, text=True, timeout=15,
                    )
                    self.assertEqual(result.returncode == 0, expected, result.stdout + result.stderr)
                    if expected:
                        manifest_text = (handoff / "SHA256SUMS").read_text(encoding="ascii")
                        self.assertIn(f"{digest}  fixture-offline.zip\n", manifest_text)
