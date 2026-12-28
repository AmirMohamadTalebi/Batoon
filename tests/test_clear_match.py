"""Offline stale cancellation and guarded update/clear race tests."""
import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class ClearMatchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.directory) / "state.sqlite3"

    def stores(self):
        return bt.MemoryStateStore(), bt.SQLiteStateStore(self.path, project_key="cancel")

    async def test_old_cancel_cannot_clear_new_same_stage_revision(self):
        for store in self.stores():
            state = bt.BoundState(store, (42, 7))
            await state.set("draft", data={"revision": 1, "quantity": 1, "notes": ["keep"]})
            await state.update_match("draft", expected_data={"revision": 1}, data={"revision": 2})
            self.assertFalse(await state.clear_match("draft", expected_data={"revision": 1}))
            self.assertEqual(await state.get(), bt.ConversationState("draft", {
                "revision": 2, "quantity": 1, "notes": ["keep"],
            }))
            self.assertTrue(await state.clear_match("draft", expected_data={"revision": 2, "quantity": 1}))
            self.assertIsNone(await state.get())
            self.assertFalse(await state.clear_match("draft", expected_data={"revision": 2}))

    async def test_two_competing_edit_or_cancel_one_wins(self):
        memory = bt.MemoryStateStore()
        for first_store, second_store in ((memory, memory), (bt.SQLiteStateStore(self.path, project_key="race"),
                                                           bt.SQLiteStateStore(self.path, project_key="race"))):
            first, second = bt.BoundState(first_store, (42, 7)), bt.BoundState(second_store, (42, 7))
            await first.set("draft", data={"revision": "new-1", "quantity": 1})
            updated, cleared = await asyncio.gather(
                first.update_match("draft", expected_data={"revision": "new-1"},
                                   data={"revision": "new-2", "quantity": 5}),
                second.clear_match("draft", expected_data={"revision": "new-1"}),
            )
            self.assertNotEqual(updated is not None, cleared)
            if cleared:
                self.assertIsNone(await first.get())
            else:
                self.assertEqual(await second.get(), bt.ConversationState("draft", {
                    "revision": "new-2", "quantity": 5,
                }))

    async def test_exact_scalar_types_and_missing_guard_and_stage(self):
        for store in self.stores():
            state = bt.BoundState(store, (42, 7))
            await state.set("draft", data={"zero": 0, "false": False, "null": None})
            for expected, guard in (("other", {"zero": 0}), ("draft", {"zero": False}),
                                    ("draft", {"false": 0}), ("draft", {"missing": None})):
                self.assertFalse(await state.clear_match(expected, expected_data=guard))
            self.assertEqual((await state.get()).data, {"zero": 0, "false": False, "null": None})
            self.assertTrue(await state.clear_match("draft", expected_data={"zero": 0, "false": False, "null": None}))

    async def test_preflight_invalid_guards_no_database(self):
        disk = bt.SQLiteStateStore(self.path, project_key="cancel")
        state = bt.BoundState(disk, (42, 7))
        for expected, guard in ((None, {"revision": 1}), ("draft", {}), ("draft", {"revision": 1.0}),
                                ("draft", {"revision": []}), ("draft", {"revision": chr(0xd800)})):
            with self.assertRaises((ValueError, TypeError)):
                await state.clear_match(expected, expected_data=guard)
            with self.assertRaises((ValueError, TypeError)):
                await disk.clear_match(42, 7, expected, expected_data=guard)
        self.assertFalse(self.path.exists())

    async def test_project_chat_user_isolation_and_reopen(self):
        for project, chat, user in (("cancel", 42, 7), ("other", 42, 7), ("cancel", 42, 8), ("cancel", 43, 7)):
            await bt.SQLiteStateStore(self.path, project_key=project).set(chat, user, "draft", data={"revision": 3})
        self.assertTrue(await bt.SQLiteStateStore(self.path, project_key="cancel").clear_match(
            42, 7, "draft", expected_data={"revision": 3}))
        self.assertIsNone(await bt.SQLiteStateStore(self.path, project_key="cancel").get(42, 7))
        for project, chat, user in (("other", 42, 7), ("cancel", 42, 8), ("cancel", 43, 7)):
            self.assertEqual((await bt.SQLiteStateStore(self.path, project_key=project).get(chat, user)).data,
                             {"revision": 3})

    async def test_custom_capability_no_fallback_detached_input_and_bool_receipt(self):
        class Legacy:
            get, set, clear, clear_if = (AsyncMock() for _ in range(4))
        legacy = Legacy()
        with self.assertRaises(NotImplementedError):
            await bt.BoundState(legacy, (42, 7)).clear_match("draft", expected_data={"revision": 1})
        for mock in (legacy.get, legacy.set, legacy.clear, legacy.clear_if):
            mock.assert_not_awaited()

        entered, resume = asyncio.Event(), asyncio.Event()
        callback = AsyncMock(return_value=True)
        class Capable(bt.MatchingClearStateStore):
            get, set, clear = (AsyncMock() for _ in range(3))
            async def clear_match(self, chat_id, user_id, expected, *, expected_data):
                entered.set()
                await resume.wait()
                return await callback(chat_id, user_id, expected, expected_data=expected_data)

        state = bt.BoundState(Capable(), (42, 7))
        guard = {"revision": 1}
        task = asyncio.create_task(state.clear_match("draft", expected_data=guard))
        try:
            await asyncio.wait_for(entered.wait(), 3)
            guard["revision"] = 2
        finally:
            resume.set()
        self.assertTrue(await task)
        callback.assert_awaited_once_with(42, 7, "draft", expected_data={"revision": 1})
        callback.return_value = 1
        with self.assertRaisesRegex(TypeError, "must return a boolean"):
            await state.clear_match("draft", expected_data={"revision": 1})
