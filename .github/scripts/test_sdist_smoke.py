"""In-memory acceptance/rejection regressions for the CI-only sdist gate."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
import shutil
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from sdist_smoke import SOURCE_ROOT_FILES, main as sdist_main, retain_artifacts, verify_sdist
from test_release_artifact_identity import BETA, LICENSE, METADATA, PACKAGE, WHEEL_NAME, wheel_data
from wheel_smoke import verify_wheel_artifact


class SourceDistValidationTests(unittest.TestCase):
    root = "batoon-0.0.0"

    def setUp(self):
        paths = SOURCE_ROOT_FILES | {
            "batoon/__main__.py", "batoon/py.typed", "tests/guide_fixture.py", "tests/fixtures/guide_examples.json",
            "tests/test_cli.py", "tests/typing/consumer.py",
        }
        contents = {name: name.encode("utf-8") for name in paths}
        self.tracked = {name: sha256(payload).digest() for name, payload in contents.items()}
        self.entries = [
            (f"{self.root}/{name}", tarfile.REGTYPE, payload) for name, payload in contents.items()
        ]
        self.entries.append((f"{self.root}/PKG-INFO", tarfile.REGTYPE,
                             b"License-Expression: LicenseRef-Batoon-Use-1.0\nLicense-File: LICENSE\n"))

    def verify(self, entries, tracked=None, **metadata):
        data = BytesIO()
        with tarfile.open(fileobj=data, mode="w") as archive:
            for name, kind, payload in entries:
                member = tarfile.TarInfo(name)
                member.type = kind
                if kind == tarfile.REGTYPE:
                    member.size = len(payload)
                    archive.addfile(member, BytesIO(payload))
                else:
                    if kind in (tarfile.SYMTYPE, tarfile.LNKTYPE):
                        member.linkname = "batoon/__main__.py"
                    archive.addfile(member)
        data.seek(0)
        with tarfile.open(fileobj=data) as archive:
            return verify_sdist(archive, self.root, self.tracked if tracked is None else tracked, **metadata)

    def test_accepts_expected_tracked_files_and_backend_metadata(self):
        self.assertEqual(self.verify(self.entries), len(self.tracked))

    def test_retains_only_verified_files_and_manifest_in_new_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sources = root / "sources"
            sources.mkdir()
            names = ("tracked.tar", "batoon-1.0.0b1.tar.gz", "batoon-1.0.0b1-py3-none-any.whl")
            artifacts = []
            for name in names:
                path = sources / name
                data = name.encode("ascii")
                path.write_bytes(data)
                artifacts.append((path, sha256(data).hexdigest()))

            retained = retain_artifacts(root, artifacts)
            self.assertEqual(retained.parent, root)
            self.assertEqual({path.name for path in retained.iterdir()}, {*names, "SHA256SUMS"})
            self.assertEqual((retained / "SHA256SUMS").read_bytes(), "".join(
                f"{digest}  {path.name}\n" for path, digest in sorted(artifacts, key=lambda item: item[0].name)
            ).encode("ascii"))
            for path, _ in artifacts:
                self.assertEqual((retained / path.name).read_bytes(), path.read_bytes())

            (sources / names[1]).write_bytes(b"same name, changed contents")
            with self.assertRaisesRegex(ValueError, "changed before retention"):
                retain_artifacts(root, artifacts)
            self.assertEqual(set(root.iterdir()), {retained, sources})

    def test_retention_cleanup_failure_is_reported_by_cli_on_failure_or_interrupt(self):
        note = "Could not remove the incomplete local retention directory."
        for failure in (OSError("synthetic write failure"), KeyboardInterrupt("internal detail")):
            with self.subTest(failure=type(failure)), tempfile.TemporaryDirectory() as directory:
                parent = Path(directory)
                source = parent / "tracked.tar"
                source.write_bytes(b"synthetic archive")
                digest = sha256(source.read_bytes()).hexdigest()
                original_open = Path.open
                original_cleanup = shutil.rmtree

                def fail_manifest(path, *args, **kwargs):
                    if path.name == "SHA256SUMS":
                        raise failure
                    return original_open(path, *args, **kwargs)

                def fail_retention_cleanup(path, *args, **kwargs):
                    if Path(path).name.startswith("batoon-verified-"):
                        raise OSError("synthetic cleanup failure")
                    return original_cleanup(path, *args, **kwargs)

                def retain_fixture(_scratch, destination):
                    retain_artifacts(destination, ((source, digest),))

                with (patch("sdist_smoke.smoke", side_effect=retain_fixture),
                      patch.object(Path, "open", fail_manifest),
                      patch("sdist_smoke.shutil.rmtree", side_effect=fail_retention_cleanup),
                      redirect_stdout(StringIO()) as output, redirect_stderr(StringIO()) as errors,
                      self.assertRaises(SystemExit) as caught):
                    sdist_main(["--keep-artifacts", str(parent)])
                self.assertEqual(output.getvalue(), "")
                if isinstance(failure, KeyboardInterrupt):
                    self.assertEqual(caught.exception.code, 130)
                    self.assertIn("interrupted before completion was confirmed", errors.getvalue())
                    self.assertNotIn("internal detail", errors.getvalue())
                    self.assertIn(note, errors.getvalue())
                else:
                    self.assertEqual(errors.getvalue(), "")
                    self.assertIn("synthetic write failure", caught.exception.code)
                    self.assertIn(note, caught.exception.code)
                incomplete, = parent.glob("batoon-verified-*")
                self.assertTrue((incomplete / source.name).is_file())
                self.assertFalse((incomplete / "SHA256SUMS").exists())

    def test_rejects_mismatched_license_bytes_and_metadata(self):
        with self.assertRaisesRegex(ValueError, "changed tracked"):
            self.verify([(name, kind, b"wrong" if name.endswith("/LICENSE") else data)
                         for name, kind, data in self.entries])
        headers = self.entries[-1][2]
        for bad in (headers.replace(b"LicenseRef-Batoon-Use-1.0", b"MIT"),
                    headers + b"License-File: OTHER\n", b"Missing: license\n"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "exact Batoon license"):
                self.verify(self.entries[:-1] + [(f"{self.root}/PKG-INFO", tarfile.REGTYPE, bad)])

    def test_requires_both_metadata_copies_to_match_static_direct_dependencies(self):
        headers = self.entries[-1][2]
        matching = headers + b"Requires-Dist: HTTPX<1,>=0.28\n"
        root_info = (f"{self.root}/PKG-INFO", tarfile.REGTYPE, matching)
        egg_info = (f"{self.root}/batoon.egg-info/PKG-INFO", tarfile.REGTYPE, matching)
        expected = ["httpx>=0.28,<1"]
        self.assertEqual(self.verify(self.entries[:-1] + [root_info, egg_info],
                                     expected_dependencies=expected), len(self.tracked))
        for mismatched in (
            headers, matching + b"Requires-Dist: HTTPX>=0.28,<1\n",
            headers + b"Requires-Dist: httpx>=0.28\n",
            matching + b"Dynamic: Requires-Dist\n",
        ):
            for path in (root_info[0], egg_info[0]):
                with self.subTest(path=path, metadata=mismatched), self.assertRaisesRegex(ValueError, "direct dependencies"):
                    self.verify(self.entries[:-1] + [
                        (name, kind, mismatched if name == path else payload)
                        for name, kind, payload in (root_info, egg_info)
                    ], expected_dependencies=expected)

    def test_sdist_derived_wheel_matches_direct_dependencies_despite_recomputed_record(self):
        matching = METADATA + b"Requires-Dist: HTTPX<1,>=0.28\n"
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / "batoon").mkdir()
            for name, payload in PACKAGE.items():
                (source / name).write_bytes(payload)

            def verify(metadata):
                verify_wheel_artifact(WHEEL_NAME, wheel_data(metadata=metadata), BETA, LICENSE,
                                      ">=3.11", source_root=source,
                                      expected_dependencies=["httpx>=0.28,<1"])

            verify(matching)
            for metadata in (
                METADATA,
                METADATA + b"Requires-Dist: httpx>=0.28\n",
                matching + b"Requires-Dist: HTTPX>=0.28,<1\n",
                matching + b"Dynamic: Requires-Dist\n",
                METADATA + b"Requires-Dist: ???\n",
            ):
                with self.subTest(metadata=metadata), self.assertRaisesRegex(ValueError, "direct dependencies"):
                    verify(metadata)

    def test_rejects_traversal_absolute_and_backslash_paths(self):
        for name in (f"{self.root}/../outside", "/absolute", f"{self.root}/docs/a\\b"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "unsafe path"):
                self.verify(self.entries + [(name, tarfile.REGTYPE, b"synthetic")])

    def test_rejects_symlinks_and_hardlinks(self):
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "nonregular"):
                self.verify(self.entries + [(f"{self.root}/docs/link.md", kind, b"")])

    def test_rejects_duplicate_file_and_unexpected_empty_directory(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.verify(self.entries + [self.entries[0]])
        with self.assertRaisesRegex(ValueError, "unexpected empty directory"):
            self.verify(self.entries + [(f"{self.root}/empty", tarfile.DIRTYPE, b"")])

    def test_rejects_untracked_or_hidden_source_files(self):
        unknown = (f"{self.root}/batoon/untracked.py", tarfile.REGTYPE, b"synthetic")
        with self.assertRaisesRegex(ValueError, "unexpected files"):
            self.verify(self.entries + [unknown])
        hidden = "docs/.env.synthetic"
        payload = b"synthetic-only"
        with self.assertRaisesRegex(ValueError, "forbidden hidden"):
            self.verify(
                self.entries + [(f"{self.root}/{hidden}", tarfile.REGTYPE, payload)],
                {**self.tracked, hidden: sha256(payload).digest()},
            )

    def test_rejects_missing_typing_fixture_or_changed_tracked_content(self):
        with self.assertRaisesRegex(ValueError, "omitted"):
            self.verify([entry for entry in self.entries if not entry[0].endswith("/consumer.py")])
        with self.assertRaisesRegex(ValueError, "changed tracked"):
            self.verify([
                (name, kind, b"mutated" if name.endswith("/guide_examples.json") else payload)
                for name, kind, payload in self.entries
            ])
