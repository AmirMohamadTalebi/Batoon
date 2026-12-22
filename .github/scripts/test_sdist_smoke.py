"""In-memory acceptance/rejection regressions for the CI-only sdist gate."""
from hashlib import sha256
from io import BytesIO
import tarfile
import unittest

from sdist_smoke import SOURCE_ROOT_FILES, verify_sdist


class SourceDistValidationTests(unittest.TestCase):
    root = "batoon-0.0.0"

    def setUp(self):
        paths = SOURCE_ROOT_FILES | {
            "batoon/__main__.py", "batoon/py.typed", "docs/stylesheets/batoon.css",
            "tests/test_cli.py", "tests/typing/consumer.py",
        }
        contents = {name: name.encode("utf-8") for name in paths}
        self.tracked = {name: sha256(payload).digest() for name, payload in contents.items()}
        self.entries = [
            (f"{self.root}/{name}", tarfile.REGTYPE, payload) for name, payload in contents.items()
        ]
        self.entries.append((f"{self.root}/PKG-INFO", tarfile.REGTYPE, b"generated fixture"))

    def verify(self, entries, tracked=None):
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
            return verify_sdist(archive, self.root, self.tracked if tracked is None else tracked)

    def test_accepts_expected_tracked_files_and_backend_metadata(self):
        self.assertEqual(self.verify(self.entries), len(self.tracked))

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
                (name, kind, b"mutated" if name.endswith("/batoon.css") else payload)
                for name, kind, payload in self.entries
            ])
