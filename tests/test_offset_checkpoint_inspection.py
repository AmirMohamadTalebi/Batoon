"""Read-only offset diagnostics exercise temporary SQLite files, never Bale."""

from contextlib import chdir, closing
from dataclasses import FrozenInstanceError
from pathlib import Path
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import batoon as bt
from batoon.offset_store import OffsetCheckpoint


class OffsetCheckpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "workspace #1 %20.sqlite3"

    async def test_uncreated_path_and_unrelated_db_remain_untouched(self):
        store = bt.ProjectStores.sqlite(self.path, project_key="support-bot").offsets
        with patch.object(sqlite3, "connect", side_effect=AssertionError("Cannot open an absent database")):
            missing = await store.inspect_checkpoint()
        self.assertEqual(missing, OffsetCheckpoint("missing_database", "support-bot"))
        self.assertEqual(missing.scope, "project")
        self.assertFalse(self.path.exists())
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE unrelated (marker TEXT)")
            db.execute("INSERT INTO unrelated VALUES('retained')")
        before = self.path.read_bytes()
        self.assertEqual(await store.inspect_checkpoint(), OffsetCheckpoint("missing_table", "support-bot"))
        self.assertEqual(self.path.read_bytes(), before)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(), [("unrelated",)])

    async def test_anchored_read_only_lookup_never_mixes_legacy_or_case_distinct_projects(self):
        alt = self.root / "other-workdir"
        alt.mkdir()
        with chdir(self.root):
            chosen = bt.ProjectStores.sqlite(self.path.name, project_key="Support").offsets
        legacy = bt.SQLiteOffsetStore(self.path)
        await legacy.save(701)
        with chdir(alt):
            self.assertEqual(await chosen.inspect_checkpoint(), OffsetCheckpoint("missing_table", "Support"))
            await chosen.advance(0)
        other = bt.SQLiteOffsetStore(self.path, project_key="support")
        self.assertEqual(await other.inspect_checkpoint(), OffsetCheckpoint("unset", "support"))
        self.assertFalse((alt / self.path.name).exists())
        await other.advance(19)
        await chosen.advance(7)
        await chosen.advance(0)
        saved = self.path.read_bytes()
        self.assertEqual(await other.inspect_checkpoint(), OffsetCheckpoint("stored", "support", 19))
        self.assertEqual(await chosen.inspect_checkpoint(), OffsetCheckpoint("stored", "Support", 7))
        legacy_checkpoint = await legacy.inspect_checkpoint()
        self.assertEqual(legacy_checkpoint, OffsetCheckpoint("stored", None, 701))
        self.assertEqual(legacy_checkpoint.scope, "legacy")
        self.assertNotIn("Support", repr(await chosen.inspect_checkpoint()))
        self.assertEqual(self.path.read_bytes(), saved)
        with self.assertRaises(FrozenInstanceError):
            legacy_checkpoint.status = "unset"

    async def test_zero_is_stored_not_unset(self):
        store = bt.SQLiteOffsetStore(self.path)
        self.assertIsNone(await store.load())
        self.assertEqual(await store.inspect_checkpoint(), OffsetCheckpoint("unset", None))
        await store.advance(0)
        self.assertEqual(await store.inspect_checkpoint(), OffsetCheckpoint("stored", None, 0))

    async def test_incompatible_or_corrupt_storage_is_not_reported_as_missing_or_repaired(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE batoon_polling_offsets_v1 (project_key TEXT PRIMARY KEY COLLATE NOCASE, next_offset INTEGER)")
            db.execute("INSERT INTO batoon_polling_offsets_v1 VALUES('other', 22)")
            db.execute("CREATE TABLE batoon_polling_offset (slot INTEGER PRIMARY KEY, next_offset INTEGER)")
            db.execute("INSERT INTO batoon_polling_offset VALUES(1, 'private-bad-offset')")
        snapshot = self.path.read_bytes()
        with self.assertRaisesRegex(sqlite3.DatabaseError, "Incompatible"):
            await bt.SQLiteOffsetStore(self.path, project_key="Other").inspect_checkpoint()
        with self.assertRaisesRegex(TypeError, "integer") as caught:
            await bt.SQLiteOffsetStore(self.path).inspect_checkpoint()
        self.assertNotIn("private-bad-offset", str(caught.exception))
        self.assertEqual(self.path.read_bytes(), snapshot)
        invalid = self.root / "not-a-database.sqlite3"
        invalid.write_bytes(b"not a SQLite database")
        with self.assertRaises(sqlite3.DatabaseError):
            await bt.SQLiteOffsetStore(invalid).inspect_checkpoint()

    async def test_duplicate_legacy_rows_fail_without_choosing_an_arbitrary_cursor(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE batoon_polling_offset(slot INTEGER, next_offset INTEGER)")
            db.executemany("INSERT INTO batoon_polling_offset VALUES(?, ?)", [(1, 8), (1, 900)])
        store = bt.SQLiteOffsetStore(self.path)
        before = self.path.read_bytes()
        for attempt in (store.load, store.inspect_checkpoint, lambda: store.advance(1000)):
            with self.assertRaisesRegex(sqlite3.DatabaseError, "Incompatible"):
                await attempt()
        self.assertEqual(self.path.read_bytes(), before)

    async def test_legacy_trigger_cannot_silently_change_the_cursor(self):
        store = bt.SQLiteOffsetStore(self.path)
        await store.save(8)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TRIGGER synthetic_rewrite AFTER UPDATE ON batoon_polling_offset
                BEGIN UPDATE batoon_polling_offset SET next_offset=900 WHERE slot=1; END""")
        before = self.path.read_bytes()
        for attempt in (store.load, store.inspect_checkpoint,
                        lambda: store.advance(9), lambda: store.save(9)):
            with self.assertRaisesRegex(sqlite3.DatabaseError, "Incompatible"):
                await attempt()
        self.assertEqual(self.path.read_bytes(), before)

    def test_direct_and_bundled_constructors_reject_invalid_persistent_paths_without_io(self):
        with patch.object(sqlite3, "connect", side_effect=AssertionError("No construction side effects")):
            for path in ("", " \t", ".", "..", ":memory:", "bad\0path"):
                with self.subTest(path=path):
                    for make in (bt.SQLiteOffsetStore, lambda value: bt.ProjectStores.sqlite(value, project_key="ok")):
                        with self.assertRaisesRegex(ValueError, "persistent SQLite"):
                            make(path)
            for path in (None, True, 17):
                with self.subTest(path=path), self.assertRaisesRegex(TypeError, "filesystem path"):
                    bt.SQLiteOffsetStore(path)
        self.assertEqual(list(self.root.iterdir()), [])


    @unittest.skipUnless(os.name == "posix", "uses native POSIX filename encoding")
    def test_unencodable_sqlite_path_is_rejected_without_leaking_filename(self):
        bad = self.root / "private-db\ud800.sqlite3"
        for make in (
            bt.SQLiteOffsetStore,
            lambda path: bt.SQLiteStateStore(path, project_key="ok"),
            lambda path: bt.SQLiteWebhookReceiptStore(path, project_key="ok"),
            lambda path: bt.ProjectStores.sqlite(path, project_key="ok"),
        ):
            with (patch.object(sqlite3, "connect", side_effect=AssertionError("no DB I/O")),
                  patch.object(Path, "stat", side_effect=AssertionError("no path probe"))):
                with self.assertRaisesRegex(ValueError, "local filesystem encoding") as caught:
                    make(bad)
                self.assertNotIn("private-db", str(caught.exception))
                self.assertIsNone(caught.exception.__context__)
        self.assertEqual(list(self.root.iterdir()), [])
