"""Offline integration tests of the explicit SQLite project-store bundle."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import patch

import batoon as bt


class ProjectStoresTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "trusted local file.sqlite3"

    async def test_constructor_opens_nothing_and_only_used_store_initializes_its_table(self):
        with (
            patch.object(sqlite3, "connect", side_effect=AssertionError("no DB I/O at construction")),
            patch.object(Path, "stat", side_effect=AssertionError("no path probe at construction")),
        ):
            stores = bt.ProjectStores.sqlite(self.path, project_key="work-project")

        self.assertFalse(self.path.exists())
        self.assertIsInstance(stores.state, bt.SQLiteStateStore)
        self.assertIsInstance(stores.offsets, bt.SQLiteOffsetStore)
        self.assertIsInstance(stores.receipts, bt.SQLiteWebhookReceiptStore)
        self.assertEqual(repr(stores), "ProjectStores()")
        with self.assertRaises(FrozenInstanceError):
            stores.state = None

        self.assertIsNone(await stores.receipts.status(7))
        self.assertFalse(self.path.exists())
        await stores.state.set(-42, 5, "waiting")
        with closing(sqlite3.connect(self.path)) as db:
            tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        self.assertEqual(tables, [("batoon_conversation_state_v1",)])

    async def test_same_file_and_ids_are_isolated_in_all_three_stores(self):
        a = bt.ProjectStores.sqlite(self.path, project_key="support")
        b = bt.ProjectStores.sqlite(self.path, project_key="Support")
        await a.state.set(-42, 5, "a", data={"topic": "آغاز"})
        await a.offsets.save(500)
        a_claim = await a.receipts.claim(499)
        self.assertEqual(a_claim.outcome, "claimed")
        await a.receipts.complete(a_claim.handle)

        self.assertIsNone(await b.state.get(-42, 5))
        self.assertIsNone(await b.offsets.load())
        self.assertIsNone(await b.receipts.status(499))
        await b.state.set(-42, 5, "b", data={"topic": "پایان"})
        await b.offsets.save(800)
        b_claim = await b.receipts.claim(499)
        self.assertEqual(b_claim.outcome, "claimed")
        await b.receipts.mark_uncertain(b_claim.handle)

        self.assertEqual(await a.state.get(-42, 5), bt.ConversationState("a", {"topic": "آغاز"}))
        self.assertEqual(await b.state.get(-42, 5), bt.ConversationState("b", {"topic": "پایان"}))
        self.assertEqual(await a.offsets.load(), 500)
        self.assertEqual(await b.offsets.load(), 800)
        self.assertEqual(await a.receipts.status(499), "completed")
        self.assertEqual(await b.receipts.status(499), "uncertain")
        self.assertTrue(await b.state.clear(-42, 5))
        self.assertEqual((await a.state.get(-42, 5)).state, "a")

    async def test_reopened_bundle_matches_direct_stores_and_persisted_project(self):
        direct_state = bt.SQLiteStateStore(self.path, project_key="example")
        await direct_state.set(-42, 5, "start")
        original = bt.ProjectStores.sqlite(self.path, project_key="example")
        await original.offsets.save(42)
        claim = await original.receipts.claim(41)
        self.assertEqual(claim.outcome, "claimed")
        await original.receipts.complete(claim.handle)

        reopened = bt.ProjectStores.sqlite(str(self.path), project_key="example")
        self.assertIsNot(original.state, reopened.state)
        self.assertEqual(await reopened.state.get(-42, 5), bt.ConversationState("start", {}))
        self.assertEqual(await reopened.offsets.load(), 42)
        self.assertEqual(await reopened.receipts.status(41), "completed")
        self.assertEqual((await reopened.receipts.claim(41)).outcome, "completed")
        self.assertEqual(await bt.SQLiteOffsetStore(self.path, project_key="example").load(), 42)
        direct_receipts = bt.SQLiteWebhookReceiptStore(self.path, project_key="example")
        self.assertEqual(await direct_receipts.status(41), "completed")

    async def test_legacy_no_key_cursor_is_neither_read_nor_migrated(self):
        legacy = bt.SQLiteOffsetStore(self.path)
        await legacy.save(250)
        scoped = bt.ProjectStores.sqlite(self.path, project_key="legacy-later")
        self.assertIsNone(await scoped.offsets.load())
        await scoped.offsets.save(70)
        self.assertEqual(await legacy.load(), 250)
        self.assertEqual(await scoped.offsets.load(), 70)
        await legacy.save(251)
        self.assertEqual(await scoped.offsets.load(), 70)
        self.assertIsNone(await scoped.receipts.status(70))

    async def test_relative_path_is_captured_when_all_three_stores_are_constructed(self):
        initial_dir = self.path.parent
        alternate_dir = initial_dir / "other"
        alternate_dir.mkdir()
        with patch("pathlib.os.getcwd", return_value=str(initial_dir)):
            stores = bt.ProjectStores.sqlite(Path("relative.sqlite3"), project_key="relative")
        with patch("pathlib.os.getcwd", return_value=str(alternate_dir)):
            await stores.state.set(42, 5, "bound")
            await stores.offsets.save(10)
            self.assertEqual((await stores.receipts.claim(9)).outcome, "claimed")
        self.assertFalse((alternate_dir / "relative.sqlite3").exists())
        reopened = bt.ProjectStores.sqlite(initial_dir / "relative.sqlite3", project_key="relative")
        self.assertEqual((await reopened.state.get(42, 5)).state, "bound")
        self.assertEqual(await reopened.offsets.load(), 10)
        self.assertEqual(await reopened.receipts.status(9), "processing")

    async def test_invalid_path_or_key_never_creates_any_database(self):
        with patch.object(sqlite3, "connect", side_effect=AssertionError("invalid inputs cannot open DB")):
            for path in (None, 42, b"bad"):
                with self.subTest(path=path), self.assertRaisesRegex(TypeError, "filesystem path"):
                    bt.ProjectStores.sqlite(path, project_key="valid")
            for path in ("", "   ", ":memory:", Path(":memory:"), "bad\0file", ".", Path("..")):
                with self.subTest(path=path), self.assertRaisesRegex(ValueError, "persistent SQLite"):
                    bt.ProjectStores.sqlite(path, project_key="valid")
            for key in (None, True, 42):
                with self.subTest(key=key), self.assertRaisesRegex(TypeError, "project_key"):
                    bt.ProjectStores.sqlite(self.path, project_key=key)
            for key in ("", " ", "sp aces", "x" * 65, "ناشناخته"):
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "project_key"):
                    bt.ProjectStores.sqlite(self.path, project_key=key)
        self.assertFalse(self.path.exists())

    async def test_missing_parent_is_not_created_by_factory_or_operations(self):
        target = self.path.parent / "missing" / "state.sqlite3"
        stores = bt.ProjectStores.sqlite(target, project_key="no-mkdir")
        self.assertFalse(target.parent.exists())
        self.assertIsNone(await stores.receipts.status(1))
        with self.assertRaises(sqlite3.OperationalError):
            await stores.state.set(42, 5, "requires-existing-parent")
        self.assertFalse(target.parent.exists())
