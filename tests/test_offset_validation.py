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

    async def test_polling_preflights_entire_sqlite_batch_before_dispatch(self):
        class InheritedStore(bt.SQLiteOffsetStore):
            pass

        maximum = (1 << 63) - 1
        for cls, key in ((bt.SQLiteOffsetStore, None), (InheritedStore, "synthetic")):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as directory:
                store = cls(Path(directory) / "cursor.db", project_key=key)
                await store.save(6)
                bot = AsyncMock(spec=bt.Bot)
                bot.get_me.return_value = {}
                bot.call.side_effect = [{"url": ""}, [{"update_id": maximum}, {"update_id": 6}]]
                router, hook = AsyncMock(spec=bt.Router), AsyncMock()
                with self.assertRaisesRegex(ValueError, "SQLite integer range"):
                    await bt.start_polling(bot, router, offset_store=store, on_error=hook)
                router.dispatch.assert_not_awaited()
                hook.assert_not_awaited()
                self.assertEqual(await store.load(), 6)

                stop = RuntimeError("end synthetic polling")
                bot.call.side_effect = [{"url": ""}, [{"update_id": maximum - 1}], stop]
                with self.assertRaisesRegex(RuntimeError, "end synthetic polling"):
                    await bt.start_polling(bot, router, offset_store=store)
                self.assertEqual(router.dispatch.await_count, 1)
                self.assertEqual(await store.load(), maximum)
                self.assertEqual(bot.call.await_args_list[-1].kwargs["offset"], maximum)

    async def test_loaded_offset_must_fit_the_selected_sqlite_writer_before_polling(self):
        too_large = 1 << 63

        class CustomLoader(bt.SQLiteOffsetStore):
            async def load(self):
                return too_large

        class WideWriter(CustomLoader):
            async def advance(self, next_offset):
                raise AssertionError("This fixture never receives a batch.")

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cursor.db"
            bot = AsyncMock(spec=bt.Bot)
            bot.get_me.return_value = {}
            router = AsyncMock(spec=bt.Router)
            bot.call.side_effect = [{"url": ""}, AssertionError("No getUpdates for an invalid cursor.")]
            with self.assertRaisesRegex(ValueError, "SQLite integer range"):
                await bt.start_polling(bot, router, offset_store=CustomLoader(path))
            bot.call.assert_awaited_once_with("getWebhookInfo")
            router.dispatch.assert_not_awaited()
            self.assertFalse(path.exists())

            bot.call.side_effect = [{"url": ""}, RuntimeError("end synthetic polling")]
            with self.assertRaisesRegex(RuntimeError, "end synthetic polling"):
                await bt.start_polling(bot, router, offset_store=WideWriter(path))
            self.assertEqual(bot.call.await_args_list[-1].args, ("getUpdates",))
            self.assertEqual(bot.call.await_args_list[-1].kwargs["offset"], too_large)
            router.dispatch.assert_not_awaited()
            self.assertFalse(path.exists())

    async def test_polling_does_not_impose_sqlite_limits_on_custom_writer(self):
        class CustomStore(bt.SQLiteOffsetStore):
            async def advance(self, next_offset):
                saved.append(next_offset)

        maximum = (1 << 63) - 1
        with tempfile.TemporaryDirectory() as directory:
            saved = []
            store = CustomStore(Path(directory) / "cursor.db")
            bot = AsyncMock(spec=bt.Bot)
            bot.get_me.return_value = {}
            bot.call.side_effect = [
                {"url": ""}, [{"update_id": maximum}], RuntimeError("end synthetic polling"),
            ]
            router = AsyncMock(spec=bt.Router)
            with self.assertRaisesRegex(RuntimeError, "end synthetic polling"):
                await bt.start_polling(bot, router, offset_store=store)
            router.dispatch.assert_awaited_once()
            self.assertEqual(saved, [maximum + 1])
            self.assertEqual(bot.call.await_args_list[-1].kwargs["offset"], maximum + 1)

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

    async def test_legacy_table_without_conflict_target_stops_before_first_update(self):
        for rows in ([], [(1, 7)]):
            with self.subTest(rows=rows), tempfile.TemporaryDirectory() as directory:
                db = Path(directory) / "legacy.db"
                with closing(sqlite3.connect(db)) as con, con:
                    con.execute("CREATE TABLE batoon_polling_offset (slot INTEGER, next_offset INTEGER)")
                    con.executemany("INSERT INTO batoon_polling_offset VALUES (?, ?)", rows)
                snapshot = db.read_bytes()
                store = bt.SQLiteOffsetStore(db)
                for read in (store.load, store.inspect_checkpoint):
                    with self.assertRaisesRegex(sqlite3.DatabaseError, "Incompatible") as caught:
                        await read()
                    self.assertIsNone(caught.exception.__context__)
                await self.assert_rejected_before_poll(store, sqlite3.DatabaseError)
                self.assertEqual(db.read_bytes(), snapshot)

                # Legacy tables need not use the exact current CREATE TABLE
                # text: a real unique conflict target is equally usable.
                with closing(sqlite3.connect(db)) as con, con:
                    con.execute("CREATE UNIQUE INDEX offset_slot ON batoon_polling_offset(slot)")
                before = db.read_bytes()
                expected = 7 if rows else None
                self.assertEqual(await store.load(), expected)
                self.assertEqual((await store.inspect_checkpoint()).next_offset, expected)
                self.assertEqual(db.read_bytes(), before)
                await store.advance(8)
                self.assertEqual(await store.load(), 8)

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
