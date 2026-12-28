"""Read-only existing-draft resume keeps exact scope/schema and writer recheck."""
import asyncio
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import batoon as bt


class RevisionedReadResumeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.directory) / "state.sqlite3"

    async def test_resume_while_other_connection_holds_reserved_writer_lock(self):
        store = bt.SQLiteStateStore(self.path, project_key="draft")
        state = bt.BoundState(store, (42, 7))
        await state.set("draft", data={"revision": 123, "quantity": 3})
        with closing(sqlite3.connect(self.path, timeout=1.0)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            try:
                # The writer is deliberately still reserved while this read
                # returns an existing snapshot. No time-based racing release.
                with patch("batoon.state.secrets.randbits") as entropy:
                    receipt = await asyncio.wait_for(
                        state.open_revisioned("draft", data={"quantity": 99}), timeout=3.0)
                    self.assertEqual(receipt, bt.RevisionedDraft(
                        bt.ConversationState("draft", {"revision": 123, "quantity": 3}), 123, False))
                    self.assertIsNone(await asyncio.wait_for(
                        state.open_revisioned("different"), timeout=3.0))
                    entropy.assert_not_called()
            finally:
                writer.rollback()
        self.assertEqual(await state.get(), bt.ConversationState("draft", {
            "revision": 123, "quantity": 3,
        }))

    async def test_absence_probe_is_not_permission_to_create_conflicting_stage(self):
        path = self.path
        class ConflictAfterProbe(bt.SQLiteStateStore):
            probes = 0
            def _peek(self, key):
                snapshot = super()._peek(key)
                if snapshot is None:
                    self.probes += 1
                    # Another independent writer creates a conflicting stage
                    # after the read observed absence, before the writer recheck.
                    other = bt.SQLiteStateStore(path, project_key="draft")
                    other._set(key, "confirmed", '{"revision": 777, "quantity": 5}')
                return snapshot

        store = ConflictAfterProbe(self.path, project_key="draft")
        state = bt.BoundState(store, (42, 7))
        with patch("batoon.state.secrets.randbits") as entropy:
            self.assertIsNone(await state.open_revisioned("draft", data={"quantity": 1}))
            entropy.assert_not_called()
        self.assertEqual(store.probes, 1)
        self.assertEqual(await state.get(), bt.ConversationState("confirmed", {
            "revision": 777, "quantity": 5,
        }))

    async def test_absence_probe_rechecks_and_resumes_concurrent_same_stage(self):
        path = self.path
        class OpenAfterProbe(bt.SQLiteStateStore):
            def _peek(self, key):
                snapshot = super()._peek(key)
                if snapshot is None:
                    other = bt.SQLiteStateStore(path, project_key="draft")
                    other._set(key, "draft", '{"revision": 777, "quantity": 5}')
                return snapshot

        state = bt.BoundState(OpenAfterProbe(self.path, project_key="draft"), (42, 7))
        with patch("batoon.state.secrets.randbits") as entropy:
            receipt = await state.open_revisioned("draft", data={"quantity": 1})
            entropy.assert_not_called()
        self.assertEqual(receipt, bt.RevisionedDraft(
            bt.ConversationState("draft", {"revision": 777, "quantity": 5}), 777, False))

    async def test_existing_record_with_invalid_schema_or_trigger_still_fails(self):
        store = bt.SQLiteStateStore(self.path, project_key="draft")
        state = bt.BoundState(store, (42, 7))
        await state.set("draft", data={"revision": 3})
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""
                CREATE TRIGGER synthetic_bad AFTER UPDATE ON batoon_conversation_state_v1
                BEGIN SELECT 1; END
            """)
        with patch("batoon.state.secrets.randbits") as entropy:
            with self.assertRaisesRegex(sqlite3.DatabaseError, "Incompatible"):
                await state.open_revisioned("draft")
            entropy.assert_not_called()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TRIGGER synthetic_bad")
            db.execute("ALTER TABLE batoon_conversation_state_v1 ADD COLUMN incompatible TEXT")
        with self.assertRaisesRegex(sqlite3.DatabaseError, "Incompatible"):
            await state.open_revisioned("draft")
