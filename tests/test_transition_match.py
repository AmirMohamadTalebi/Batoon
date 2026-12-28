"""Offline cross-provider guarded stage transition and real temporary SQLite fixtures."""
import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class TransitionMatchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.directory) / "state.sqlite3"

    def stores(self):
        return bt.MemoryStateStore(), bt.SQLiteStateStore(self.path, project_key="support")

    async def test_old_confirmation_rejected_after_same_stage_revision_change(self):
        for store in self.stores():
            state = bt.BoundState(store, (-42, 7))
            await state.set("confirm", data={"revision": 1, "amount": 1000, "notes": ["keep"]})
            await state.update_data({"revision": 2, "amount": 1500}, expected="confirm")
            self.assertFalse(await state.transition_match("confirm", "accepted", expected_data={"revision": 1}))
            self.assertEqual(await state.get(), bt.ConversationState("confirm", {
                "revision": 2, "amount": 1500, "notes": ["keep"],
            }))
            self.assertTrue(await state.transition_match("confirm", "accepted",
                                                        expected_data={"revision": 2, "amount": 1500},
                                                        data={"revision": 3, "approved": True}))
            self.assertEqual(await state.get(), bt.ConversationState("accepted", {
                "revision": 3, "amount": 1500, "notes": ["keep"], "approved": True,
            }))
            self.assertFalse(await state.transition_match("confirm", "accepted", expected_data={"revision": 2}))

    async def test_exact_scalar_types_absence_and_multi_key_match(self):
        for store in self.stores():
            state = bt.BoundState(store, (42, 7))
            await state.set("pending", data={"zero": 0, "false": False, "null": None,
                                             "float": 1.0, "text": "1", "uuid": "v1"})
            for expected in ({"zero": False}, {"false": 0}, {"missing": None}, {"float": 1},
                             {"text": 1}, {"uuid": "V1"}, {"zero": 0, "uuid": "old"}):
                self.assertFalse(await state.transition_match("pending", "done", expected_data=expected))
            self.assertTrue(await state.transition_match("pending", "done",
                                                         expected_data={"zero": 0, "false": False,
                                                                        "null": None, "text": "1", "uuid": "v1"}))
            self.assertEqual((await state.get()).data["float"], 1.0)
            missing = bt.BoundState(store, (42, 8))
            self.assertFalse(await missing.transition_match("pending", "done", expected_data={"uuid": "v1"}))
            self.assertIsNone(await missing.get())

    async def test_competing_writers_only_one_wins_and_reopen(self):
        shared = bt.MemoryStateStore()
        for first_store, second_store in ((shared, shared),
            (bt.SQLiteStateStore(self.path, project_key="race"), bt.SQLiteStateStore(self.path, project_key="race"))):
            first, second = bt.BoundState(first_store, (-22, 7)), bt.BoundState(second_store, (-22, 7))
            await first.set("confirm", data={"revision": "new-1", "kept": ["note"]})
            outcomes = await asyncio.gather(
                first.transition_match("confirm", "done", expected_data={"revision": "new-1"}, data={"winner": "first"}),
                second.transition_match("confirm", "done", expected_data={"revision": "new-1"}, data={"winner": "second"}),
            )
            self.assertEqual(sorted(outcomes), [False, True])
            winner = "first" if outcomes[0] else "second"
            self.assertEqual(await second.get(), bt.ConversationState("done", {
                "revision": "new-1", "kept": ["note"], "winner": winner,
            }))
        reopened = bt.SQLiteStateStore(self.path, project_key="race")
        self.assertEqual((await reopened.get(-22, 7)).state, "done")

    async def test_preflight_invalid_guard_or_patch_creates_no_database(self):
        class Hostile(dict):
            def items(self):
                raise AssertionError("custom mapping executed")

        disk = bt.SQLiteStateStore(self.path, project_key="support")
        memory = bt.MemoryStateStore()
        cases = [
            (None, "done", {"revision": 1}, None),
            ("pending", "pending", {"revision": 1}, None),
            ("pending", "done", {}, None),
            ("pending", "done", Hostile(revision=1), None),
            ("pending", "done", {"revision": 1.0}, None),
            ("pending", "done", {"revision": []}, None),
            ("pending", "done", {"revision": {}}, None),
            ("pending", "done", {"revision": 2**63}, None),
            ("pending", "done", {"revision": "x" * 513}, None),
            ("pending", "done", {"revision": "\ud800"}, None),
            ("pending", "done", {"": 1}, None),
            ("pending", "done", {True: 1}, None),
            ("pending", "done", {"x" * 129: 1}, None),
            ("pending", "done", {str(i): i for i in range(17)}, None),
            ("pending", "done", {"revision": 1}, {"private-marker": object()}),
        ]
        for store in (disk, memory):
            state = bt.BoundState(store, (42, 7))
            for expected, target, guard, patch in cases:
                with self.assertRaises((ValueError, TypeError)) as error:
                    await state.transition_match(expected, target, expected_data=guard, data=patch)
                self.assertNotIn("private-marker", str(error.exception))
                with self.assertRaises((ValueError, TypeError)):
                    await store.transition_match(42, 7, expected, target, expected_data=guard, data=patch)
            self.assertFalse(self.path.exists())
        self.assertIsNone(await memory.get(42, 7))

    async def test_project_chat_user_isolation(self):
        for project, chat, user in (("primary", 42, 7), ("other", 42, 7), ("primary", 42, 8), ("primary", 43, 7)):
            await bt.SQLiteStateStore(self.path, project_key=project).set(chat, user, "confirm",
                                                                        data={"revision": 3})
        store = bt.SQLiteStateStore(self.path, project_key="primary")
        self.assertTrue(await store.transition_match(42, 7, "confirm", "done",
                                                     expected_data={"revision": 3}))
        for project, chat, user in (("other", 42, 7), ("primary", 42, 8), ("primary", 43, 7)):
            self.assertEqual(await bt.SQLiteStateStore(self.path, project_key=project).get(chat, user),
                             bt.ConversationState("confirm", {"revision": 3}))

    async def test_custom_capability_no_fallback_detached_input_and_exact_receipt(self):
        class Legacy:
            get, set, clear, transition, transition_merge = (AsyncMock() for _ in range(5))
        legacy = Legacy()
        with self.assertRaisesRegex(NotImplementedError, "atomic matching transitions"):
            await bt.BoundState(legacy, (42, 7)).transition_match("confirm", "done", expected_data={"revision": 3})
        for mock in (legacy.get, legacy.set, legacy.clear, legacy.transition, legacy.transition_merge):
            mock.assert_not_awaited()

        entered, resume = asyncio.Event(), asyncio.Event()
        callback = AsyncMock(return_value=bt.ConversationState("done", {"revision": 3, "notes": ["original"]}))
        class Capable(bt.MatchingTransitionStateStore):
            get, set, clear = (AsyncMock() for _ in range(3))
            async def transition_match(self, chat_id, user_id, expected, new_state, *, expected_data, data=None):
                entered.set()
                await resume.wait()
                return await callback(chat_id, user_id, expected, new_state, expected_data=expected_data, data=data)

        state = bt.BoundState(Capable(), (42, 7))
        guard, patch = {"revision": 3}, {"notes": ["original"]}
        task = asyncio.create_task(state.transition_match("confirm", "done", expected_data=guard, data=patch))
        try:
            await asyncio.wait_for(entered.wait(), 3)
            guard["revision"] = 4
            patch["notes"].append("late")
        finally:
            resume.set()
        self.assertTrue(await task)
        callback.assert_awaited_once_with(42, 7, "confirm", "done",
                                          expected_data={"revision": 3}, data={"notes": ["original"]})
        callback.reset_mock()
        callback.return_value = True  # booleans alone cannot certify merged data
        with self.assertRaisesRegex(TypeError, "must return a native ConversationState"):
            await state.transition_match("confirm", "done", expected_data={"revision": 3})
        callback.assert_awaited_once()
