"""Explicit offset namespaces. Only temporary SQLite files, no Bale traffic."""
import asyncio
import sqlite3
import tempfile
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

import batoon as bt


class KeyedOffsetTests(unittest.IsolatedAsyncioTestCase):
    async def test_old_and_new_slots_are_independent_even_if_the_file_has_history(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "bots.db"
            old = bt.SQLiteOffsetStore(p)
            await old.save(750)
            a, b = (bt.SQLiteOffsetStore(p, project_key=k) for k in ("Support", "support"))
            self.assertIsNone(await a.load())
            self.assertIsNone(await b.load())
            await asyncio.gather(a.advance(7), b.advance(19))
            await asyncio.gather(a.advance(5), b.advance(11), a.advance(23), old.advance(400))
            self.assertEqual(await bt.SQLiteOffsetStore(p, project_key="Support").load(), 23)
            self.assertEqual(await bt.SQLiteOffsetStore(p, project_key="support").load(), 19)
            self.assertEqual(await old.load(), 750)
            await b.save(0)
            self.assertEqual(await a.load(), 23)
            self.assertEqual(await b.load(), 0)
            with closing(sqlite3.connect(p)) as db:
                self.assertEqual(db.execute("SELECT slot, next_offset FROM batoon_polling_offset").fetchall(), [(1, 750)])
                self.assertEqual(db.execute("SELECT COUNT(*) FROM batoon_polling_offsets_v1").fetchone(), (2,))

    async def test_keyed_only_never_creates_or_infers_legacy_slot_and_validates_input(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "bots.db"
            for key, error in ((True, TypeError), (b"key", TypeError), ("", ValueError),
                               ("-a", ValueError), ("a/b", ValueError), ("a"*65, ValueError),
                               ("دو", ValueError), ("a\n", ValueError)):
                with self.assertRaises(error):
                    bt.SQLiteOffsetStore(p, project_key=key)
            self.assertFalse(p.exists())
            name = "A.1-_" + "x"*59
            s = bt.SQLiteOffsetStore(p, project_key=name)
            self.assertFalse(p.exists())
            await s.advance(0)
            with closing(sqlite3.connect(p)) as db:
                self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),
                                 [("batoon_polling_offsets_v1",)])
            self.assertIsNone(await bt.SQLiteOffsetStore(p).load())

    async def test_incompatible_keyed_table_is_rejected_before_read_write_or_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "old.db"
            with closing(sqlite3.connect(p)) as db, db:
                db.execute("CREATE TABLE batoon_polling_offsets_v1 (project_key TEXT PRIMARY KEY COLLATE NOCASE, next_offset INTEGER)")
                db.execute("INSERT INTO batoon_polling_offsets_v1 VALUES('Bot', 75)")
            s = bt.SQLiteOffsetStore(p, project_key="bot")
            for op in (s.load, lambda: s.save(1), lambda: s.advance(100)):
                with self.assertRaisesRegex(sqlite3.DatabaseError, "Incompatible"):
                    await op()
            with closing(sqlite3.connect(p)) as db:
                self.assertEqual(db.execute("SELECT * FROM batoon_polling_offsets_v1").fetchall(), [("Bot", 75)])
            old = bt.SQLiteOffsetStore(p)
            await old.advance(2)
            self.assertEqual(await old.load(), 2)

    async def test_writes_reserve_schema_before_validation_for_both_offset_scopes(self):
        for key, table in ((None, "batoon_polling_offset"),
                           ("bot", "batoon_polling_offsets_v1")):
            with self.subTest(project_key=key), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "offsets.db"
                store = bt.SQLiteOffsetStore(path, project_key=key)
                await store.save(3)
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute("CREATE TABLE unrelated (value TEXT)")
                    db.execute("INSERT INTO unrelated VALUES ('keep')")

                real_connect = store._connect
                attempts = []

                @contextmanager
                def try_schema_change(*args, **kwargs):
                    with real_connect(*args, **kwargs) as checked:
                        # Deterministic injection after validation, before either
                        # write path proceeds; no timing-sensitive threads.
                        with closing(sqlite3.connect(path, timeout=0)) as other, other:
                            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                                other.execute(f"""
                                    CREATE TRIGGER unexpected AFTER UPDATE ON {table}
                                    BEGIN DELETE FROM unrelated; END
                                """)
                        attempts.append(True)
                        yield checked

                with patch.object(store, "_connect", side_effect=try_schema_change):
                    await store.save(4)
                    await store.advance(7)
                    await store.advance(2)
                self.assertEqual(len(attempts), 3)
                self.assertEqual(await store.load(), 7)
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(db.execute("SELECT value FROM unrelated").fetchall(),
                                     [("keep",)])
