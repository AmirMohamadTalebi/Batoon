"""Deferred offline fixtures for compare-and-clear SQLite polling checkpoints."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import batoon as bt


class OffsetCheckpointClearTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "offset #1 %20.sqlite3"

    async def test_exact_value_clear_is_atomic_and_scope_specific(self):
        legacy = bt.SQLiteOffsetStore(self.path)
        upper = bt.SQLiteOffsetStore(self.path, project_key="Support")
        lower = bt.SQLiteOffsetStore(self.path, project_key="support")
        await legacy.save(7)
        await upper.save(7)
        await lower.save(7)
        self.assertFalse(await upper.clear_checkpoint(6))
        self.assertEqual((await upper.inspect_checkpoint()).next_offset, 7)
        self.assertTrue(await upper.clear_checkpoint(7))
        self.assertFalse(await upper.clear_checkpoint(7))
        self.assertEqual((await upper.inspect_checkpoint()).status, "unset")
        self.assertEqual((await lower.inspect_checkpoint()).next_offset, 7)
        self.assertEqual((await legacy.inspect_checkpoint()).next_offset, 7)
        # Exact zero is a stored value, not absence.
        await legacy.save(0)
        self.assertTrue(await legacy.clear_checkpoint(0))
        self.assertEqual((await legacy.inspect_checkpoint()).status, "unset")
        self.assertEqual((await lower.inspect_checkpoint()).next_offset, 7)
        self.assertTrue(await lower.clear_checkpoint(7))
        self.assertEqual((await lower.inspect_checkpoint()).status, "unset")

    async def test_clear_never_creates_database_or_table_for_missing_scope(self):
        legacy = bt.SQLiteOffsetStore(self.path)
        keyed = bt.SQLiteOffsetStore(self.path, project_key="sample")
        with patch.object(sqlite3, "connect", side_effect=AssertionError("Must not open absent database")):
            self.assertFalse(await legacy.clear_checkpoint(0))
            self.assertFalse(await keyed.clear_checkpoint(0))
        self.assertFalse(self.path.exists())
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE unrelated (marker TEXT)")
            db.execute("INSERT INTO unrelated VALUES('retained')")
        before = self.path.read_bytes()
        self.assertFalse(await legacy.clear_checkpoint(0))
        self.assertFalse(await keyed.clear_checkpoint(0))
        self.assertEqual(self.path.read_bytes(), before)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),
                             [("unrelated",)])
            self.assertEqual(db.execute("SELECT marker FROM unrelated").fetchall(), [("retained",)])

    async def test_corrupt_rows_and_incompatible_schema_fail_without_mutation(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE batoon_polling_offset (slot INTEGER PRIMARY KEY, next_offset INTEGER)")
            db.execute("INSERT INTO batoon_polling_offset VALUES(1, CAST(? AS TEXT))", (b"private-offset\xff",))
            db.execute("CREATE TABLE batoon_polling_offsets_v1 (project_key TEXT PRIMARY KEY COLLATE NOCASE, next_offset INTEGER)")
            db.execute("INSERT INTO batoon_polling_offsets_v1 VALUES('sample', 9)")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(TypeError, "integer") as caught:
            await bt.SQLiteOffsetStore(self.path).clear_checkpoint(0)
        self.assertNotIn("private-offset", str(caught.exception))
        with self.assertRaisesRegex(sqlite3.DatabaseError, "Incompatible"):
            await bt.SQLiteOffsetStore(self.path, project_key="sample").clear_checkpoint(9)
        self.assertEqual(self.path.read_bytes(), before)

    async def test_incompatible_delete_trigger_cannot_change_unrelated_data(self):
        store = bt.SQLiteOffsetStore(self.path)
        await store.save(9)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE unrelated (marker TEXT)")
            db.execute("INSERT INTO unrelated VALUES('retained')")
            db.execute("""CREATE TRIGGER destructive_fixture AFTER DELETE ON batoon_polling_offset
                BEGIN DELETE FROM unrelated; END""")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(sqlite3.DatabaseError, "Incompatible"):
            await store.clear_checkpoint(9)
        self.assertEqual(self.path.read_bytes(), before)

    async def test_replaced_path_before_connect_does_not_clear_new_database(self):
        original = bt.SQLiteOffsetStore(self.path)
        replacement_path = self.root / "replacement.sqlite3"
        replacement = bt.SQLiteOffsetStore(replacement_path)
        await original.save(9)
        await replacement.save(9)
        with closing(sqlite3.connect(replacement_path)) as db, db:
            db.execute("CREATE TABLE replacement_marker(value TEXT)")
            db.execute("INSERT INTO replacement_marker VALUES('retained')")
        actual_connect = sqlite3.connect

        def replace_before_open(*args, **kwargs):
            replacement_path.replace(self.path)
            self.assertEqual(args, (f"{self.path.as_uri()}?mode=rw",))
            self.assertEqual(kwargs, {"uri": True})
            return actual_connect(*args, **kwargs)

        with patch.object(sqlite3, "connect", side_effect=replace_before_open):
            self.assertFalse(await original.clear_checkpoint(9))
        self.assertEqual((await original.inspect_checkpoint()).next_offset, 9)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT value FROM replacement_marker").fetchall(), [("retained",)])

    async def test_invalid_expected_value_rejected_before_path_or_database_access(self):
        store = bt.SQLiteOffsetStore(self.path)
        with patch.object(Path, "stat", side_effect=AssertionError("Must not inspect path")), \
             patch.object(sqlite3, "connect", side_effect=AssertionError("Must not access database")):
            for value in (True, False, None, "9", 1.0, -1, 2 ** 63):
                with self.assertRaises((TypeError, ValueError)):
                    await store.clear_checkpoint(value)
        self.assertFalse(self.path.exists())
