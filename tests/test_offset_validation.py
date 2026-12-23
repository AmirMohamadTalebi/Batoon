"""Durable offset checks with a temporary SQLite file and fake Bale responses."""
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import chdir, closing
from pathlib import Path
from unittest.mock import AsyncMock

import httpx

import batoon as bt


class OffsetValidationTests(unittest.IsolatedAsyncioTestCase):
    def test_memory_sentinel_is_rejected_before_creating_a_literal_database(self):
        with tempfile.TemporaryDirectory() as directory, chdir(directory):
            for value in (":memory:", Path(":memory:")):
                for key in (None, "synthetic"):
                    with self.subTest(path=value, key=key), self.assertRaisesRegex(ValueError, "persistent SQLite"):
                        bt.SQLiteOffsetStore(value, project_key=key)
            self.assertEqual(list(Path.cwd().iterdir()), [])

    @unittest.skipIf(os.name == "nt", "a colon in a filename is not portable to Windows")
    async def test_explicit_disk_path_to_old_literal_file_still_works(self):
        with tempfile.TemporaryDirectory() as directory, chdir(directory):
            existing = Path.cwd() / ":memory:"
            legacy = bt.SQLiteOffsetStore(existing)
            await legacy.save(41)
            with self.assertRaises(ValueError):
                bt.SQLiteOffsetStore(":memory:")
            self.assertEqual(await bt.SQLiteOffsetStore("./:memory:").load(), 41)
            keyed = bt.SQLiteOffsetStore(existing, project_key="synthetic")
            self.assertIsNone(await keyed.load())
            await keyed.advance(7)
            self.assertEqual(await bt.SQLiteOffsetStore("./:memory:", project_key="synthetic").load(), 7)
            self.assertEqual(await legacy.load(), 41)

    async def test_save_validates_before_sqlite_coercion_or_file_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "offset.db"
            store = bt.SQLiteOffsetStore(db)
            for value, kind in ((None, TypeError), (False, TypeError), (True, TypeError),
                                (1.0, TypeError), ("17", TypeError), (-1, ValueError)):
                with self.subTest(value=value), self.assertRaises(kind):
                    await store.save(value)
                self.assertFalse(db.exists())
            self.assertIsNone(await store.load())
            # This change does not redefine save() to only move forward.
            for value in (17, 0, 9):
                await store.save(value)
                self.assertEqual(await bt.SQLiteOffsetStore(db).load(), value)
            with self.assertRaises(ValueError):
                await store.save(-1)
            self.assertEqual(await store.load(), 9)

    async def test_sqlite_offset_range_is_checked_before_creation_or_write(self):
        max_offset = (1 << 63) - 1
        for key in (None, "synthetic"):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as directory:
                db = Path(directory) / "offset.db"
                store = bt.SQLiteOffsetStore(db, project_key=key)
                for operation in (store.save, store.advance):
                    with self.assertRaisesRegex(ValueError, "SQLite integer range"):
                        await operation(max_offset + 1)
                    self.assertFalse(db.exists())
                await store.save(max_offset)
                self.assertEqual(await store.load(), max_offset)
                for operation in (store.save, store.advance):
                    with self.assertRaisesRegex(ValueError, "SQLite integer range"):
                        await operation(max_offset + 1)
                    self.assertEqual(await store.load(), max_offset)

    async def test_corrupt_persisted_row_is_not_rewritten_or_sent(self):
        for value, kind in ((-1, ValueError), (3.75, TypeError), ("DO_NOT_ECHO", TypeError),
                            (b"DO_NOT_ECHO", TypeError), (None, TypeError)):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as directory:
                db = Path(directory) / "old.db"
                store = bt.SQLiteOffsetStore(db)
                # The nullable legacy column lets us distinguish NULL from no row.
                with closing(sqlite3.connect(db)) as con, con:
                    con.execute("CREATE TABLE batoon_polling_offset (slot INTEGER PRIMARY KEY, next_offset INTEGER)")
                    con.execute("INSERT INTO batoon_polling_offset VALUES (1, ?)", (value,))
                with self.assertRaises(kind) as caught:
                    await store.load()
                self.assertNotIn("DO_NOT_ECHO", str(caught.exception))
                await self.assert_rejected_before_poll(store, kind)
                with closing(sqlite3.connect(db)) as con:
                    self.assertEqual(con.execute("SELECT slot,next_offset FROM batoon_polling_offset").fetchall(),
                                     [(1, value)])

    async def test_custom_stores_are_checked_at_polling_boundary(self):
        for value, kind in ((False, TypeError), (True, TypeError), (-100, ValueError),
                            (4.5, TypeError), ("0", TypeError), ({}, TypeError)):
            with self.subTest(value=value):
                store = AsyncMock(spec=bt.OffsetStore)
                store.load.return_value = value
                await self.assert_rejected_before_poll(store, kind)
                store.save.assert_not_awaited()

    async def assert_rejected_before_poll(self, store, kind):
        def fake(request):
            name = request.url.path.rsplit("/", 1)[-1]
            self.assertIn(name, ("getWebhookInfo", "getMe"))
            return httpx.Response(200, json={"ok": True, "result": {"url": ""} if request.url.path.endswith("/getWebhookInfo") else {}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
            hook, router = AsyncMock(), AsyncMock(spec=bt.Router)
            with self.assertRaises(kind):
                await bt.start_polling(bt.Bot("TEST", http_client=http), router, offset_store=store, on_error=hook)
            hook.assert_not_awaited()
            router.dispatch.assert_not_awaited()

    async def test_valid_zero_positive_and_empty_custom_cursor_reach_http(self):
        for offset in (None, 0, 17):
            seen = []
            def fake(request):
                if request.url.path.endswith("/getUpdates"):
                    seen.append(json.loads(request.content))
                    return httpx.Response(429, json={"ok": False})
                return httpx.Response(200, json={"ok": True, "result": {"url": ""} if request.url.path.endswith("/getWebhookInfo") else {}})
            async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
                s = AsyncMock(spec=bt.OffsetStore)
                s.load.return_value = offset
                with self.subTest(offset=offset), self.assertRaises(bt.APIError):
                    await bt.App(bt.Bot("TEST", http_client=http)).start(offset_store=s)
                expected = {"timeout": 20}
                if offset is not None:
                    expected["offset"] = offset
                self.assertEqual(seen, [expected])
