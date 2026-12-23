"""Deferred offline regressions for atomic conversation data merges."""
import asyncio
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class UpdateStateDataTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.path = Path(holder.name) / "state.sqlite3"
        self.memory = bt.MemoryStateStore()

    def sqlite(self, project="test"):
        return bt.SQLiteStateStore(self.path, project_key=project)

    async def test_bound_shallow_merge_preserves_name_and_other_keys(self):
        for store in (self.memory, self.sqlite()):
            with self.subTest(store=type(store).__name__):
                state = bt.BoundState(store, (-10, 7))
                self.assertIsNone(await state.update_data({"new": 1}))
                self.assertIsNone(await state.get())
                await state.set("waiting", data={"keep": 1, "options": {"old": True}})
                self.assertIsNone(await state.update_data({"new": 2}, expected="wrong"))
                self.assertEqual(await state.get(), bt.ConversationState(
                    "waiting", {"keep": 1, "options": {"old": True}},
                ))
                patch = {"options": {"list": ["اول"]}, "empty": None}
                result = await state.update_data(patch, expected="waiting")
                expected = bt.ConversationState(
                    "waiting", {"keep": 1, "options": {"list": ["اول"]}, "empty": None},
                )
                self.assertEqual(result, expected)
                patch["options"]["list"].append("caller edit")
                result.data["options"]["list"].append("result edit")
                self.assertEqual(await state.get(), expected)
                self.assertEqual(await state.update_data({}), expected)

    async def test_concurrent_disjoint_updates_are_not_lost(self):
        for first, second in ((self.memory, self.memory), (self.sqlite(), self.sqlite())):
            with self.subTest(store=type(first).__name__):
                await first.set(8, 3, "waiting", data={"original": True})
                barrier = threading.Barrier(2, timeout=8)

                def write(store, key):
                    barrier.wait()
                    return asyncio.run(store.update_data(8, 3, {key: key}, expected="waiting"))

                left, right = await asyncio.gather(
                    asyncio.to_thread(write, first, "left"),
                    asyncio.to_thread(write, second, "right"),
                    return_exceptions=True,
                )
                # Join both workers before temporary-file cleanup, even when one fails.
                for result in (left, right):
                    if isinstance(result, BaseException):
                        raise result
                self.assertIsNotNone(left)
                self.assertIsNotNone(right)
                self.assertEqual(await second.get(8, 3), bt.ConversationState(
                    "waiting", {"original": True, "left": "left", "right": "right"},
                ))

    async def test_validation_precedes_sqlite_io_and_legacy_methods_untouched(self):
        disk = self.sqlite()
        cyclic = {}
        cyclic["self"] = cyclic
        for bad in (None, [], {"x": float("inf")}, {4: False}, {"x": "\ud800"}, cyclic):
            for store in (self.memory, disk):
                with self.assertRaises((ValueError, TypeError)):
                    await store.update_data(1, 2, bad)
        with self.assertRaises(ValueError):
            await disk.update_data(1, 2, {}, expected=" ")
        with self.assertRaises(TypeError):
            await disk.update_data(True, 2, {})
        self.assertFalse(self.path.exists())

        class Legacy:
            get, set, clear, update_data = (AsyncMock() for _ in range(4))

        with self.assertRaisesRegex(NotImplementedError, "atomic"):
            await bt.BoundState(Legacy(), (1, 2)).update_data({"x": 1})
        for mock in (Legacy.get, Legacy.set, Legacy.clear, Legacy.update_data):
            mock.assert_not_awaited()

    async def test_bound_state_delegates_to_explicit_custom_capability(self):
        returned = bt.ConversationState("waiting", {"x": 1})
        update = AsyncMock(return_value=returned)

        class Custom(bt.UpdatingStateStore):
            get, set, clear = (AsyncMock() for _ in range(3))

            async def update_data(self, chat_id, user_id, data, *, expected=None):
                return await update(chat_id, user_id, data, expected=expected)

        store = Custom()
        bound = bt.BoundState(store, (-4, 9))
        self.assertIs(await bound.update_data({"x": 1}, expected="waiting"), returned)
        update.assert_awaited_once_with(-4, 9, {"x": 1}, expected="waiting")
        for mock in (store.get, store.set, store.clear):
            mock.assert_not_awaited()

    async def test_bound_custom_store_gets_detached_patch_before_suspending(self):
        entered = asyncio.Event()
        resume = asyncio.Event()

        class Custom(bt.UpdatingStateStore):
            get, set, clear = (AsyncMock() for _ in range(3))

            async def update_data(self, chat_id, user_id, data, *, expected=None):
                entered.set()
                await resume.wait()
                return bt.ConversationState(expected, data)

        store = Custom()
        invalid_bound = bt.BoundState(store, (False, 3))
        with self.assertRaises(TypeError):
            await invalid_bound.update_data({"x": 1})
        self.assertFalse(entered.is_set())
        bound = bt.BoundState(store, (8, 3))
        patch = {"options": ["original"]}
        pending = asyncio.create_task(bound.update_data(patch, expected="waiting"))
        try:
            await asyncio.wait_for(entered.wait(), timeout=3)
            patch["options"].append("for another update")
        finally:
            resume.set()
            result = await pending
        self.assertEqual(result, bt.ConversationState("waiting", {"options": ["original"]}))
        result.data["options"].append("edit result")
        self.assertEqual(patch, {"options": ["original", "for another update"]})

    async def test_sqlite_updates_only_selected_project_chat_and_user(self):
        for store, chat, user in (
            (self.sqlite("A"), 4, 5), (self.sqlite("a"), 4, 5),
            (self.sqlite("A"), 4, 6), (self.sqlite("A"), 9, 5),
        ):
            await store.set(chat, user, "waiting", data={"unchanged": True})

        await self.sqlite("A").update_data(4, 5, {"new": 2})
        self.assertEqual(await self.sqlite("A").get(4, 5), bt.ConversationState(
            "waiting", {"unchanged": True, "new": 2},
        ))
        for store, chat, user in (
            (self.sqlite("a"), 4, 5), (self.sqlite("A"), 4, 6), (self.sqlite("A"), 9, 5),
        ):
            self.assertEqual(await store.get(chat, user), bt.ConversationState("waiting", {"unchanged": True}))

    async def test_sqlite_invalid_stored_json_is_not_rewritten(self):
        disk = self.sqlite()
        await disk.set(4, 5, "waiting")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE batoon_conversation_state_v1 SET data='not-json'")
        with self.assertRaisesRegex(ValueError, "Stored conversation state is invalid"):
            await disk.update_data(4, 5, {"safe": True})
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT data FROM batoon_conversation_state_v1").fetchone(), ("not-json",))
