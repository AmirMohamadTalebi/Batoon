"""Starter source metadata views: Windows ctime semantics without relaxed identity."""
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from batoon import __main__ as cli


def observed(entry, *, birth=100, change=100, **updates):
    """Represent the metadata exposed by each native API, not a different file."""
    fields = {name: getattr(entry, name) for name in (
        "st_mode", "st_ino", "st_dev", "st_size", "st_mtime_ns",
    )}
    fields["st_file_attributes"] = getattr(entry, "st_file_attributes", 0)
    fields["st_ctime_ns"] = change
    if birth is not None:
        fields["st_birthtime_ns"] = birth
    fields.update(updates)
    return SimpleNamespace(**fields)


class StarterWindowsMetadataTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp) / "starter"
        self.root.mkdir()
        self.child = self.root / "bot.py"
        self.child.write_bytes(b"x = 1\n")

    def test_cross_view_birthtime_and_same_view_change_time(self):
        native = self.child.lstat()
        path = observed(native, birth=100, change=100)
        descriptor = observed(native, birth=100, change=200)
        with patch.object(cli, "_STARTER_WINDOWS", True):
            self.assertTrue(cli._same_source(path, descriptor, cross_view=True))
            self.assertFalse(cli._same_source(path, descriptor))
            for wrong in (
                observed(native, birth=101, change=200),
                observed(native, birth=None, change=100),
                observed(native, birth=100, change=200, st_ino=0),
                observed(native, birth=100, change=200, st_ino=native.st_ino + 1),
                observed(native, birth=100, change=200, st_dev=native.st_dev + 1),
                observed(native, birth=100, change=200, st_size=native.st_size + 1),
                observed(native, birth=100, change=200, st_mtime_ns=native.st_mtime_ns + 1),
                observed(native, birth=100, change=200, st_mode=stat.S_IFLNK),
                observed(native, birth=100, change=200, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT),
            ):
                with self.subTest(wrong=wrong):
                    self.assertFalse(cli._same_source(path, wrong, cross_view=True))
            legacy = observed(native, birth=None, change=100)
            self.assertTrue(cli._same_source(legacy, observed(native, birth=None, change=100),
                                             cross_view=True))
            self.assertFalse(cli._same_source(legacy, observed(native, birth=None, change=200),
                                              cross_view=True))
        with patch.object(cli, "_STARTER_WINDOWS", False):
            self.assertFalse(cli._same_source(path, descriptor, cross_view=True))

    def inspect(self, *, path_mutations=None, fd_mutations=None):
        """Use real file open/read, but inject the distinct Windows metadata views."""
        path_mutations = path_mutations or {}
        fd_mutations = fd_mutations or {}
        native_lstat, native_fstat, native_read = Path.lstat, os.fstat, os.read
        root_entry = self.root.lstat()
        path_count = fd_count = read_count = 0

        def lstat(path, *args, **kwargs):
            nonlocal path_count
            result = native_lstat(path, *args, **kwargs)
            if path != self.child:
                return result
            path_count += 1
            return observed(result, **{"birth": 100, "change": 100, **path_mutations.get(path_count, {})})

        def fstat(fd):
            nonlocal fd_count
            fd_count += 1
            return observed(native_fstat(fd),
                            **{"birth": 100, "change": 200, **fd_mutations.get(fd_count, {})})

        def read(fd, size):
            nonlocal read_count
            read_count += 1
            return native_read(fd, size)

        with patch.object(cli, "_STARTER_WINDOWS", True), patch.object(Path, "lstat", new=lstat), \
                patch.object(os, "fstat", side_effect=fstat), patch.object(os, "read", side_effect=read):
            result = cli._starter_source_snapshot(self.root, "bot.py", root_entry, None)
        return result, read_count

    def test_distinct_stable_windows_metadata_views_read_the_original(self):
        result, reads = self.inspect()
        self.assertEqual(result, (b"x = 1\n", "present"))
        self.assertGreater(reads, 0)

    def test_path_or_descriptor_change_is_still_detected_before_read(self):
        for path, fd in (
            ({2: {"change": 101}}, {}),
            ({2: {"birth": 101}}, {}),
            ({2: {"st_ino": 0}}, {}),
            ({2: {"st_file_attributes": stat.FILE_ATTRIBUTE_REPARSE_POINT}}, {}),
            ({}, {1: {"birth": 101}}),
            ({}, {1: {"birth": None}}),
        ):
            with self.subTest(path=path, fd=fd):
                result, reads = self.inspect(path_mutations=path, fd_mutations=fd)
                self.assertEqual(result, (None, "changed"))
                self.assertEqual(reads, 0)

    def test_same_view_changes_after_read_do_not_return_source(self):
        for path, fd in (
            ({3: {"change": 101}}, {}),
            ({3: {"birth": 101}}, {}),
            ({}, {2: {"change": 201}}),
            ({}, {2: {"birth": 101}}),
            ({}, {2: {"birth": None}}),
            ({}, {2: {"st_size": 99}}),
            ({}, {2: {"st_ino": 0}}),
        ):
            with self.subTest(path=path, fd=fd):
                result, reads = self.inspect(path_mutations=path, fd_mutations=fd)
                self.assertEqual(result, (None, "changed"))
                self.assertGreater(reads, 0)
