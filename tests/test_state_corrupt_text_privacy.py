"""Synthetic corruption fixtures for the SQLite conversation-state read boundary."""

from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

import batoon as bt


class StateCorruptTextPrivacyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "conversations.sqlite3"
        self.store = bt.SQLiteStateStore(self.path, project_key="state-fixture")
        self.bound = bt.BoundState(self.store, (42, 7))
        await self.bound.set("آماده", data={"label": "اطلاعات ساختگی 🌱"})

    def corrupt_text(self, field, content):
        statement = {
            "state": "UPDATE batoon_conversation_state_v1 SET state=CAST(? AS TEXT)",
            "data": "UPDATE batoon_conversation_state_v1 SET data=CAST(? AS TEXT)",
        }[field]
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(statement, (content,))

    def stored_bytes(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("""
                SELECT CAST(state AS BLOB), CAST(data AS BLOB), typeof(state), typeof(data)
                FROM batoon_conversation_state_v1
            """).fetchall()

    async def assert_clean_failure(self):
        before = self.stored_bytes()
        for operation in (self.bound.get, lambda: self.bound.update_data({"new": 2}),
                          lambda: self.bound.remove_data("label"),
                          lambda: self.bound.transition("آماده", "بعدی"),
                          lambda: self.bound.transition_merge("آماده", "بعدی", data={"new": 2})):
            with self.assertRaisesRegex(ValueError, r"^Stored conversation state is invalid\.$") as error:
                await operation()
            self.assertIsNone(error.exception.__context__)
            self.assertIsNone(error.exception.__cause__)
            self.assertNotIn("private-marker", str(error.exception))
            self.assertEqual(self.stored_bytes(), before)

    async def test_invalid_utf8_in_text_is_rejected_without_leaking_state_or_data(self):
        await self.bound.set("آماده", data={"label": "سالم 😀"})
        self.assertEqual(await self.bound.get(), bt.ConversationState("آماده", {"label": "سالم 😀"}))
        self.corrupt_text("data", b'{"private-marker":"\xff"}')
        await self.assert_clean_failure()
        await self.bound.set("آماده", data={"label": "سالم"})
        self.corrupt_text("state", b"private-marker\xff")
        await self.assert_clean_failure()

    async def test_json_decoder_errors_do_not_keep_the_private_source_in_the_exception_chain(self):
        self.corrupt_text("data", b'{"private-marker":')
        await self.assert_clean_failure()
        self.corrupt_text("data", b'{"private-marker":1,"private-marker":2}')
        await self.assert_clean_failure()
