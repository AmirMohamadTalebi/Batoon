"""Ordinary native state aggregate counts, no answer enumeration or mutation."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import batoon as bt
from test_offline_network import block_external_network


class StateRecordCountTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "state.sqlite3"

    async def test_memory_and_sqlite_exact_stage_counts_follow_ordinary_lifecycle(self):
        for store in (bt.MemoryStateStore(), bt.SQLiteStateStore(self.path, project_key="shop")):
            with self.subTest(store=type(store).__name__):
                self.assertEqual(await store.count_records(), 0)
                self.assertEqual(await store.count_records(state="waiting"), 0)
                await store.set(42, 7, "waiting", data={"answer": "synthetic"})
                await store.set(43, 7, "waiting")  # Same user, different conversation record.
                await store.set(43, 8, "Waiting")
                await store.set(44, 8, "waiting ")
                await store.set(45, 9, "انتظار")
                self.assertEqual(await store.count_records(), 5)
                self.assertEqual(await store.count_records(state="waiting"), 2)
                self.assertEqual(await store.count_records(state="Waiting"), 1)
                self.assertEqual(await store.count_records(state="waiting "), 1)
                self.assertEqual(await store.count_records(state="انتظار"), 1)
                self.assertEqual(await store.count_records(state="missing"), 0)
                self.assertTrue(await store.transition(42, 7, "waiting", "review"))
                self.assertEqual(await store.count_records(), 5)
                self.assertEqual(await store.count_records(state="waiting"), 1)
                self.assertEqual(await store.count_records(state="review"), 1)
                await store.set(43, 7, "review")
                self.assertEqual(await store.count_records(), 5)
                self.assertEqual(await store.count_records(state="review"), 2)
                self.assertTrue(await store.clear(42, 7))
                self.assertFalse(await store.clear(42, 7))
                self.assertEqual(await store.count_records(), 4)
                self.assertEqual(await store.count_records(state="review"), 1)

    async def test_sqlite_same_database_separate_projects_restart_and_no_creation(self):
        alpha = bt.ProjectStores.sqlite(self.path, project_key="shop")
        beta = bt.ProjectStores.sqlite(self.path, project_key="support")
        self.assertEqual(await alpha.state.count_records(), 0)
        self.assertEqual(await beta.state.count_records(state="waiting_for_address"), 0)
        self.assertFalse(self.path.exists())
        # Initialize an ordinary different table using the SDK's public method.
        await alpha.offsets.save(5)
        before = self.path.read_bytes()
        self.assertEqual(await alpha.state.count_records(), 0)
        self.assertEqual(await beta.state.count_records(state="waiting_for_address"), 0)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(await alpha.offsets.load(), 5)

        await alpha.state.set(42, 7, "waiting_for_address", data={"form": "synthetic"})
        await alpha.state.set(43, 7, "waiting_for_address")
        await alpha.state.set(42, 8, "review")
        await beta.state.set(42, 7, "waiting_for_address")
        restarted = bt.ProjectStores.sqlite(self.path, project_key="shop")
        before = self.path.read_bytes()
        self.assertEqual(await restarted.state.count_records(), 3)
        self.assertEqual(await restarted.state.count_records(state="waiting_for_address"), 2)
        self.assertEqual(await beta.state.count_records(), 1)
        self.assertEqual(await beta.state.count_records(state="waiting_for_address"), 1)
        self.assertEqual(await restarted.state.peek(42, 7), bt.ConversationState(
            "waiting_for_address", {"form": "synthetic"}))
        self.assertEqual(self.path.read_bytes(), before)

    async def test_count_never_decodes_answer_data(self):
        for store in (bt.MemoryStateStore(), bt.SQLiteStateStore(self.path, project_key="count-only")):
            await store.set(11, 22, "waiting", data={"answer": "synthetic fixture"})
            await store.set(11, 23, "review", data={"answer": "synthetic fixture"})
            with patch("json.loads", side_effect=AssertionError("count should not decode answer data")):
                self.assertEqual(await store.count_records(), 2)
                self.assertEqual(await store.count_records(state="waiting"), 1)
            self.assertEqual((await store.peek(11, 22)).data, {"answer": "synthetic fixture"})

    async def test_invalid_explicit_stage_uses_existing_validation_without_initialization(self):
        class OtherText(str):
            pass
        for store in (bt.MemoryStateStore(), bt.SQLiteStateStore(self.path, project_key="invalid")):
            for value in ("", " ", False, 7, OtherText("waiting"), "SYNTHETIC_PRIVATE\ud800"):
                with self.assertRaises((TypeError, ValueError)) as caught:
                    await store.count_records(state=value)
                self.assertNotIn("SYNTHETIC_PRIVATE", str(caught.exception))
            self.assertEqual(await store.count_records(), 0)
        self.assertFalse(self.path.exists())
        self.assertFalse(hasattr(bt.StateStore, "count_records"))
