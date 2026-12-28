"""Offline same-stage guarded editing and temporary SQLite race fixtures."""
import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class UpdateMatchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.directory) / "state.sqlite3"

    def stores(self):
        return bt.MemoryStateStore(), bt.SQLiteStateStore(self.path, project_key="edits")

    async def test_old_edit_rejected_and_stage_unchanged(self):
        for store in self.stores():
            state = bt.BoundState(store, (42, 7))
            await state.set("draft", data={"revision": 1, "quantity": 1, "notes": ["keep"]})
            receipt = await state.update_match("draft", expected_data={"revision": 1},
                                               data={"revision": 2, "quantity": 3})
            self.assertEqual(receipt, bt.ConversationState("draft", {
                "revision": 2, "quantity": 3, "notes": ["keep"],
            }))
            receipt.data["notes"].append("local only")
            self.assertIsNone(await state.update_match("draft", expected_data={"revision": 1},
                                                       data={"revision": 2, "quantity": 99}))
            self.assertEqual((await state.get()).data, {"revision": 2, "quantity": 3, "notes": ["keep"]})
            self.assertTrue(await state.transition_match("draft", "confirmed",
                                                         expected_data={"revision": 2}))
            self.assertIsNone(await state.update_match("draft", expected_data={"revision": 2},
                                                       data={"revision": 3}))

    async def test_two_simultaneous_editors_one_rotated_revision_wins(self):
        memory = bt.MemoryStateStore()
        for first_store, second_store in ((memory, memory), (bt.SQLiteStateStore(self.path, project_key="race"),
                                                           bt.SQLiteStateStore(self.path, project_key="race"))):
            first, second = bt.BoundState(first_store, (42, 7)), bt.BoundState(second_store, (42, 7))
            await first.set("draft", data={"revision": "new-1", "keep": True})
            replies = await asyncio.gather(
                first.update_match("draft", expected_data={"revision": "new-1"},
                                   data={"revision": "new-2a", "value": "a"}),
                second.update_match("draft", expected_data={"revision": "new-1"},
                                    data={"revision": "new-2b", "value": "b"}),
            )
            winners = [reply for reply in replies if reply is not None]
            self.assertEqual(len(winners), 1)
            self.assertEqual(await second.get(), winners[0])
            self.assertTrue(winners[0].data["keep"])
            self.assertEqual(winners[0].state, "draft")

    async def test_mismatch_and_absence_and_exact_types_no_record_mutation(self):
        for store in self.stores():
            state = bt.BoundState(store, (42, 7))
            await state.set("draft", data={"flag": False, "zero": 0, "null": None})
            for guard in ({"flag": 0}, {"zero": False}, {"missing": None}, {"flag": False, "zero": True}):
                self.assertIsNone(await state.update_match("draft", expected_data=guard, data={"value": 1}))
            self.assertEqual((await state.get()).data, {"flag": False, "zero": 0, "null": None})
            missing = bt.BoundState(store, (42, 8))
            self.assertIsNone(await missing.update_match("draft", expected_data={"null": None}, data={"value": 1}))
            self.assertIsNone(await missing.get())

    async def test_preflight_invalid_guards_and_empty_patch_no_database(self):
        disk = bt.SQLiteStateStore(self.path, project_key="edits")
        state = bt.BoundState(disk, (42, 7))
        for expected, guard, patch in ((None, {"revision": 1}, {"revision": 2}),
                ("draft", {"revision": 1.0}, {"revision": 2}),
                ("draft", {}, {"revision": 2}), ("draft", {"revision": 1}, {}),
                ("draft", {"revision": 1}, {"x": object()})):
            with self.assertRaises((ValueError, TypeError)):
                await state.update_match(expected, expected_data=guard, data=patch)
            with self.assertRaises((ValueError, TypeError)):
                await disk.update_match(42, 7, expected, expected_data=guard, data=patch)
        self.assertFalse(self.path.exists())

    async def test_namespace_reopen_and_custom_receipt_validation(self):
        for project, chat, user in (("edits", 42, 7), ("other", 42, 7), ("edits", 42, 8), ("edits", 43, 7)):
            await bt.SQLiteStateStore(self.path, project_key=project).set(chat, user, "draft",
                                                                        data={"revision": 3})
        store = bt.SQLiteStateStore(self.path, project_key="edits")
        receipt = await store.update_match(42, 7, "draft", expected_data={"revision": 3}, data={"revision": 4})
        self.assertEqual(receipt, await bt.SQLiteStateStore(self.path, project_key="edits").get(42, 7))
        for project, chat, user in (("other", 42, 7), ("edits", 42, 8), ("edits", 43, 7)):
            self.assertEqual((await bt.SQLiteStateStore(self.path, project_key=project).get(chat, user)).data,
                             {"revision": 3})

        class Legacy:
            get, set, clear, update_data = (AsyncMock() for _ in range(4))
        legacy = Legacy()
        with self.assertRaises(NotImplementedError):
            await bt.BoundState(legacy, (42, 7)).update_match("draft", expected_data={"revision": 3},
                                                            data={"revision": 4})
        legacy.update_data.assert_not_awaited()

        callback = AsyncMock()
        class Capable(bt.MatchingUpdateStateStore):
            get, set, clear = (AsyncMock() for _ in range(3))
            async def update_match(self, chat_id, user_id, expected, *, expected_data, data):
                # Mutating the detached patch cannot change the caller's
                # receipt expectation, which was captured before awaiting.
                data["revision"] = 999
                return await callback(chat_id, user_id, expected, expected_data=expected_data, data=data)

        custom, patch = bt.BoundState(Capable(), (42, 7)), {"revision": 4}
        for result in (bt.ConversationState("wrong", {"revision": 4}),
                       bt.ConversationState("draft", {"revision": 4.0}),
                       bt.ConversationState("draft", {"revision": 999}),
                       bt.ConversationState("draft", {}), True):
            callback.return_value = result
            with self.assertRaises((ValueError, TypeError)):
                await custom.update_match("draft", expected_data={"revision": 3}, data=patch)
        self.assertEqual(patch, {"revision": 4})
        callback.return_value = bt.ConversationState("draft", {"revision": 4, "keep": [1]})
        typed = await custom.update_match("draft", expected_data={"revision": 3}, data=patch)
        typed.data["keep"].append(2)
        self.assertEqual(callback.return_value.data["keep"], [1])
