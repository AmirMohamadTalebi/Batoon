"""Synthetic compare-and-clear fixtures; no network or external actions."""

import asyncio
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock

import batoon as bt
from batoon.state import ConditionalClearStateStore


class ConditionalClearTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "conversations.db"
        self.memory = bt.MemoryStateStore()

    def sqlite(self, key="orders"):
        return bt.SQLiteStateStore(self.path, project_key=key)

    async def test_old_step_never_clears_a_different_step_and_missing_stays_missing(self):
        for store in (self.memory, self.sqlite()):
            with self.subTest(store=type(store).__name__):
                state = bt.BoundState(store, (-42, 7))
                self.assertFalse(await state.clear_if("waiting"))
                self.assertIsNone(await state.get())
                await state.set("waiting", data={"option": 7})
                self.assertFalse(await state.clear_if("Waiting"))
                self.assertFalse(await state.clear_if("waiting "))
                self.assertTrue(await state.transition("waiting", "recorded", data={"confirmed": True}))
                self.assertFalse(await state.clear_if("waiting"))
                self.assertEqual(await state.get(), bt.ConversationState("recorded", {"confirmed": True}))
                self.assertTrue(await state.clear_if("recorded"))
                self.assertFalse(await state.clear_if("recorded"))
                self.assertIsNone(await state.get())
                await state.set("different")
                self.assertTrue(await state.clear())  # Existing unconditional operation.

    async def test_concurrent_transition_and_clear_compare_under_one_storage_lock(self):
        for first, second in ((self.memory, self.memory), (self.sqlite(), self.sqlite())):
            with self.subTest(store=type(first).__name__):
                await first.set(42, 7, "waiting")
                barrier = threading.Barrier(2, timeout=5)

                def clear():
                    barrier.wait()
                    return asyncio.run(first.clear_if(42, 7, "waiting"))

                def advance():
                    barrier.wait()
                    return asyncio.run(second.transition(42, 7, "waiting", "recorded", data={"sent": False}))

                cleared, advanced = await asyncio.gather(
                    asyncio.to_thread(clear), asyncio.to_thread(advance), return_exceptions=True,
                )
                # A sibling SQLite worker can still own the temporary file on Windows.
                for outcome in (cleared, advanced):
                    if isinstance(outcome, BaseException):
                        raise outcome
                self.assertEqual(sorted((cleared, advanced)), [False, True])
                expected = bt.ConversationState("recorded", {"sent": False}) if advanced else None
                self.assertEqual(await second.get(42, 7), expected)

    async def test_sqlite_comparison_never_clears_another_scope(self):
        mine, peer = self.sqlite("Orders"), self.sqlite("orders")
        origins = ((mine, -42, 7), (mine, -41, 7), (mine, -42, 8), (peer, -42, 7))
        for store, chat_id, user_id in origins:
            await store.set(chat_id, user_id, "waiting")
        self.assertTrue(await mine.clear_if(-42, 7, "waiting"))
        self.assertIsNone(await mine.get(-42, 7))
        for store, chat_id, user_id in origins[1:]:
            self.assertEqual(await store.get(chat_id, user_id), bt.ConversationState("waiting", {}))

    async def test_invalid_expected_names_and_ids_are_rejected_before_backend_mutation(self):
        for store in (self.memory, self.sqlite()):
            bound = bt.BoundState(store, (42, 7))
            for expected, error in ((None, TypeError), (False, TypeError), (" ", ValueError),
                                    ("private-marker\ud800", ValueError)):
                for clear in (bound.clear_if, lambda name: store.clear_if(42, 7, name)):
                    with self.subTest(store=type(store).__name__, expected=expected), self.assertRaises(error) as caught:
                        await clear(expected)
                    self.assertNotIn("private-marker", str(caught.exception))
            with self.assertRaises(TypeError):
                await store.clear_if(True, 7, "waiting")
        self.assertFalse(self.path.exists())

    async def test_corrupt_sqlite_data_is_never_deleted_as_a_valid_matching_record(self):
        store = self.sqlite()
        await store.set(42, 7, "waiting")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE batoon_conversation_state_v1 SET data = 'synthetic-corruption'")
        with self.assertRaisesRegex(ValueError, "Stored conversation state is invalid"):
            await store.clear_if(42, 7, "waiting")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT state, data FROM batoon_conversation_state_v1").fetchall(),
                             [("waiting", "synthetic-corruption")])

    async def test_named_legacy_method_does_not_opt_in_or_trigger_unconditional_clear(self):
        class Legacy:
            def __init__(self):
                self.get, self.set, self.clear, self.clear_if = (AsyncMock() for _ in range(4))

        old = Legacy()
        with self.assertRaisesRegex(NotImplementedError, "conditional clearing"):
            await bt.BoundState(old, (42, 7)).clear_if("waiting")
        for call in (old.get, old.set, old.clear, old.clear_if):
            call.assert_not_awaited()

        class Custom(ConditionalClearStateStore):
            get, set, clear = old.get, old.set, old.clear

            async def clear_if(self, chat_id, user_id, expected):
                return await old.clear_if(chat_id, user_id, expected)

        old.clear_if.return_value = True
        bound = bt.BoundState(Custom(), (42, 7))
        with self.assertRaises(ValueError):
            await bound.clear_if(" ")
        old.clear_if.assert_not_awaited()
        self.assertIs(await bound.clear_if("waiting"), True)
        old.clear_if.assert_awaited_once_with(42, 7, "waiting")
