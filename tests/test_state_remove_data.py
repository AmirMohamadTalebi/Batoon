"""Offline fixtures for atomic deletion of selected conversation-state keys."""

import asyncio
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock

import batoon as bt
from batoon.state import RemovingStateStore


class RemoveStateDataTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(root) / "state.db"
        self.memory = bt.MemoryStateStore()

    def sqlite(self, project="support"):
        return bt.SQLiteStateStore(self.path, project_key=project)

    async def test_detached_result_exact_keys_preserved_state_and_no_implicit_creation(self):
        for store in (self.memory, self.sqlite()):
            with self.subTest(store=type(store).__name__):
                state = bt.BoundState(store, (-42, 7))
                self.assertIsNone(await state.remove_data("absent"))
                self.assertIsNone(await state.get())
                await state.set("recorded", data={"phone": None, "ایمیل": "sample", "": "empty-key",
                                                 "options": {"email": True}, "priority": 3})
                self.assertIsNone(await state.remove_data("phone", expected="different"))
                self.assertIn("phone", (await state.get()).data)
                done = await state.remove_data("phone", "ایمیل", "", "phone", "options.email", expected="recorded")
                self.assertEqual(done, bt.ConversationState("recorded", {"options": {"email": True}, "priority": 3}))
                done.data["options"]["email"] = False
                self.assertEqual(await state.get(), bt.ConversationState("recorded", {
                    "options": {"email": True}, "priority": 3,
                }))
                self.assertEqual(await state.remove_data("unknown"), await state.get())
                self.assertEqual(await state.remove_data("options", "priority"), bt.ConversationState("recorded", {}))
                self.assertEqual(await state.get(), bt.ConversationState("recorded", {}))

    async def test_disjoint_concurrent_mutations_do_not_lose_each_other(self):
        for first, second in ((self.memory, self.memory), (self.sqlite(), self.sqlite())):
            with self.subTest(store=type(first).__name__):
                await first.set(42, 7, "recorded", data={"phone": "temporary", "topic": "files"})
                barrier = threading.Barrier(2, timeout=5)

                def remove():
                    barrier.wait()
                    return asyncio.run(first.remove_data(42, 7, "phone", expected="recorded"))

                def edit():
                    barrier.wait()
                    return asyncio.run(second.update_data(42, 7, {"priority": 2}, expected="recorded"))

                result, updated = await asyncio.gather(
                    asyncio.to_thread(remove), asyncio.to_thread(edit), return_exceptions=True,
                )
                # A sibling SQLite worker can still own the temporary file on Windows.
                for outcome in (result, updated):
                    if isinstance(outcome, BaseException):
                        raise outcome
                self.assertEqual(result.state, "recorded")
                self.assertEqual(updated.state, "recorded")
                self.assertEqual(await second.get(42, 7), bt.ConversationState("recorded", {
                    "topic": "files", "priority": 2,
                }))

    async def test_invalid_key_or_expected_state_rejected_before_backend_mutation(self):
        for store in (self.memory, self.sqlite()):
            for keys, expected in (((), None), ((False,), None), (("raw\ud800",), None),
                                   (("phone",), False), (("phone",), "  ")):
                with self.subTest(store=type(store).__name__, keys=keys, expected=expected):
                    with self.assertRaises((ValueError, TypeError)) as caught:
                        await store.remove_data(42, 7, *keys, expected=expected)
                    self.assertIsNone(caught.exception.__context__)
            with self.assertRaises(TypeError):
                await store.remove_data(True, 7, "phone")
        self.assertFalse(self.path.exists())
        self.assertIsNone(await self.memory.get(42, 7))

    async def test_sqlite_missing_keys_do_not_rewrite_data_or_cross_namespaces(self):
        store = self.sqlite()
        await store.set(42, 7, "recorded", data={"message": 8})
        await self.sqlite("other").set(42, 7, "recorded", data={"message": 9})
        original = ' { "message" : 8 } '
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE batoon_conversation_state_v1 SET data = ? WHERE project_key = 'support'", (original,))
        self.assertEqual(await store.remove_data(42, 7, "absent"), bt.ConversationState("recorded", {"message": 8}))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT data FROM batoon_conversation_state_v1 WHERE project_key = 'support'")
                             .fetchone()[0], original)
        await store.remove_data(42, 7, "message")
        self.assertEqual(await self.sqlite("other").get(42, 7), bt.ConversationState("recorded", {"message": 9}))

    async def test_custom_store_opt_in_and_no_legacy_fallback(self):
        class Legacy:
            def __init__(self):
                self.get, self.set, self.clear, self.remove_data = (AsyncMock() for _ in range(4))

        old = Legacy()
        with self.assertRaisesRegex(NotImplementedError, "atomic data removal"):
            await bt.BoundState(old, (42, 7)).remove_data("phone")
        for method in (old.get, old.set, old.clear, old.remove_data):
            method.assert_not_awaited()

        class Custom(RemovingStateStore):
            get, set, clear = old.get, old.set, old.clear

            async def remove_data(self, chat_id, user_id, *keys, expected=None):
                return await old.remove_data(chat_id, user_id, *keys, expected=expected)

        snapshot = bt.ConversationState("recorded", {"topic": "files"})
        old.remove_data.return_value = snapshot
        bound = bt.BoundState(Custom(), (42, 7))
        self.assertIs(await bound.remove_data("phone", "email", expected="recorded"), snapshot)
        old.remove_data.assert_awaited_once_with(42, 7, "phone", "email", expected="recorded")


    async def test_bound_custom_removal_preflights_keys_and_expected(self):
        remove = AsyncMock(return_value=None)

        class Custom(RemovingStateStore):
            get, set, clear = (AsyncMock() for _ in range(3))

            async def remove_data(self, chat_id, user_id, *keys, expected=None):
                return await remove(chat_id, user_id, *keys, expected=expected)

        bound = bt.BoundState(Custom(), (42, 7))
        for keys, expected in (((), None), ((False,), None), (("\ud800",), None),
                               (("phone",), False), (("phone",), " ")):
            with self.subTest(keys=keys, expected=expected):
                with self.assertRaises((ValueError, TypeError)):
                    await bound.remove_data(*keys, expected=expected)
        with self.assertRaises(TypeError):
            await bt.BoundState(Custom(), (True, 7)).remove_data("phone")
        remove.assert_not_awaited()
        self.assertIsNone(await bound.remove_data("email", "phone", "email", expected="waiting"))
        remove.assert_awaited_once_with(42, 7, "email", "phone", "email", expected="waiting")
