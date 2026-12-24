"""Deferred, offline atomic pruning transition acceptance fixtures."""
import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock

import batoon as bt


_MARKER = "synthetic-private-draft-marker"


class TransitionPruneTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.directory) / "state.sqlite3"

    def stores(self):
        return (bt.MemoryStateStore(), bt.SQLiteStateStore(self.path, project_key="support"))

    async def test_prune_merge_and_stage_change_preserve_unrelated_values_both_backends(self):
        for store in self.stores():
            with self.subTest(store=type(store).__name__):
                state = bt.BoundState(store, (-42, 7))
                await state.set("collect", data={"temporary": _MARKER, "optional": None,
                                                "notes": ["original"], "summary": "old"})
                await state.update_data({"new_note": "concurrent contribution"}, expected="collect")
                incoming = {"summary": {"text": "approved", "tags": ["new"]}, "zero": 0}
                self.assertTrue(await state.transition_prune("collect", "review",
                                                             remove=("temporary", "optional", "absent", "temporary"),
                                                             data=incoming))
                incoming["summary"]["tags"].append("later mutation")
                record = await state.get()
                self.assertEqual(record, bt.ConversationState("review", {
                    "notes": ["original"], "new_note": "concurrent contribution",
                    "summary": {"text": "approved", "tags": ["new"]}, "zero": 0,
                }))
                self.assertFalse(await state.transition_prune("collect", "done", remove=("notes",)))
                self.assertEqual(await state.get(), record)
                self.assertTrue(await state.transition_prune("review", "done", remove=("zero",), data=None))
                self.assertEqual((await state.get()).data, {
                    "notes": ["original"], "new_note": "concurrent contribution",
                    "summary": {"text": "approved", "tags": ["new"]},
                })
                self.assertFalse(await bt.BoundState(store, (-42, 8)).transition_prune("collect", "review", remove=("x",)))
                self.assertIsNone(await store.get(-42, 8))

    async def test_competing_transitions_only_one_can_change_a_given_existing_stage(self):
        memory = bt.MemoryStateStore()
        for first_store, second_store in ((memory, memory), (bt.SQLiteStateStore(self.path, project_key="race"),
                                                           bt.SQLiteStateStore(self.path, project_key="race"))):
            first = bt.BoundState(first_store, (42, 7))
            second = bt.BoundState(second_store, (42, 7))
            await first.set("collect", data={"temp": _MARKER, "keep": [1, 2]})
            outcomes = await asyncio.gather(
                first.transition_prune("collect", "review-a", remove=("temp",), data={"winner": "a"}),
                second.transition_prune("collect", "review-b", remove=("temp",), data={"winner": "b"}),
            )
            self.assertEqual(sorted(outcomes), [False, True])
            winner = "a" if outcomes[0] else "b"
            self.assertEqual(await first.get(), bt.ConversationState("review-" + winner,
                                                                     {"keep": [1, 2], "winner": winner}))
            self.assertEqual(await second.get(), await first.get())

    async def test_preflight_invalid_overlap_and_shape_do_not_create_sqlite_file_or_call_worker(self):
        class CustomTuple(tuple):
            pass
        disk = bt.SQLiteStateStore(self.path, project_key="support")
        memory = bt.MemoryStateStore()
        for store in (disk, memory):
            state = bt.BoundState(store, (-42, 7))
            for expected, stage, remove, data in (
                (None, "review", ("x",), None), (" ", "review", ("x",), None),
                ("collect", "collect", ("x",), None), ("collect", "review", (), None),
                ("collect", "review", ["x"], None), ("collect", "review", CustomTuple(("x",)), None),
                ("collect", "review", (True,), None), ("collect", "review", ("\ud800",), None),
                ("collect", "review", (_MARKER,), {_MARKER: 1}),
                ("collect", "review", ("x",), {"x2": object()}),
            ):
                with self.assertRaises((ValueError, TypeError)) as caught:
                    await state.transition_prune(expected, stage, remove=remove, data=data)
                self.assertNotIn(_MARKER, str(caught.exception))
            self.assertFalse(self.path.exists())
        self.assertIsNone(await memory.get(-42, 7))
        # Built-in store direct entry points enforce the same preflight.
        for store in (disk, memory):
            with self.assertRaises(ValueError):
                await store.transition_prune(-42, 7, "collect", "review", remove=("x",), data={"x": 1})
        self.assertFalse(self.path.exists())

    async def test_sqlite_project_chat_user_isolation_and_reopen(self):
        for project, chat, user in (("support", -42, 7), ("other", -42, 7), ("support", -43, 7), ("support", -42, 8)):
            store = bt.SQLiteStateStore(self.path, project_key=project)
            await store.set(chat, user, "collect", data={"temp": _MARKER, "keep": True})
        primary = bt.SQLiteStateStore(self.path, project_key="support")
        self.assertTrue(await primary.transition_prune(-42, 7, "collect", "review", remove=("temp",)))
        self.assertEqual(await bt.SQLiteStateStore(self.path, project_key="support").get(-42, 7),
                         bt.ConversationState("review", {"keep": True}))
        for project, chat, user in (("other", -42, 7), ("support", -43, 7), ("support", -42, 8)):
            self.assertEqual(await bt.SQLiteStateStore(self.path, project_key=project).get(chat, user),
                             bt.ConversationState("collect", {"temp": _MARKER, "keep": True}))

    async def test_custom_capability_no_legacy_fallback_detached_patch_and_bool_result(self):
        class Legacy:
            get, set, clear, transition, remove_data, transition_merge = (AsyncMock() for _ in range(6))
        old = Legacy()
        with self.assertRaisesRegex(NotImplementedError, "atomic pruning transitions"):
            await bt.BoundState(old, (-42, 7)).transition_prune("collect", "review", remove=("x",))
        for mock in (old.get, old.set, old.clear, old.transition, old.remove_data, old.transition_merge):
            mock.assert_not_awaited()
        entered, resume = asyncio.Event(), asyncio.Event()
        result = AsyncMock(return_value=True)

        class Custom(bt.PruningTransitionStateStore):
            get, set, clear = (AsyncMock() for _ in range(3))

            async def transition_prune(self, chat_id, user_id, expected, new_state, *, remove, data=None):
                entered.set()
                await resume.wait()
                return await result(chat_id, user_id, expected, new_state, remove=remove, data=data)

        custom = Custom()
        state = bt.BoundState(custom, (-42, 7))
        with self.assertRaises(ValueError):
            await state.transition_prune("collect", "review", remove=("x",), data={"x": 1})
        self.assertFalse(entered.is_set())
        data = {"summary": ["original"]}
        pending = asyncio.create_task(state.transition_prune("collect", "review", remove=("temp", "temp"), data=data))
        try:
            await asyncio.wait_for(entered.wait(), timeout=3)
            data["summary"].append("later")
        finally:
            resume.set()
        self.assertTrue(await pending)
        result.assert_awaited_once_with(-42, 7, "collect", "review", remove=("temp", "temp"), data={"summary": ["original"]})
        result.reset_mock()
        result.return_value = "synthetic-private-invalid-receipt"
        with self.assertRaisesRegex(TypeError, "must return a boolean") as caught:
            await state.transition_prune("review", "done", remove=("summary",))
        self.assertNotIn("synthetic-private-invalid-receipt", str(caught.exception))
        result.assert_awaited_once_with(-42, 7, "review", "done", remove=("summary",), data=None)
        for mock in (custom.get, custom.set, custom.clear):
            mock.assert_not_awaited()
