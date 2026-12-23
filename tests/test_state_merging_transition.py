"""Deferred offline regressions for opt-in stage advancement with retained answers."""
import asyncio
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

import batoon as bt


class MergingTransitionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "state.db"
        self.memory = bt.MemoryStateStore()

    def disk(self):
        return bt.SQLiteStateStore(self.path, project_key="form")

    async def test_preserves_answers_and_shallow_overwrites_across_builtins(self):
        for store in (self.memory, self.disk()):
            with self.subTest(store=type(store).__name__):
                state = bt.BoundState(store, (-42, 7))
                self.assertFalse(await state.transition_merge("missing", "next"))
                self.assertTrue(await state.transition_merge(None, "choose", data={
                    "topic": "python", "preferences": {"old": True}, "rating": 3,
                }))
                self.assertFalse(await state.transition_merge(None, "next", data={"unwanted": 5}))
                patch = {"preferences": {"new": ["مبتدی"]}, "rating": None}
                self.assertTrue(await state.transition_merge("choose", "confirm", data=patch))
                patch["preferences"]["new"].append("after-write")
                self.assertTrue(await state.transition_merge("confirm", "done"))
                self.assertEqual(await state.get(), bt.ConversationState("done", {
                    "topic": "python", "preferences": {"new": ["مبتدی"]}, "rating": None,
                }))
                self.assertTrue(await state.transition("done", "reset"))
                self.assertEqual(await state.get(), bt.ConversationState("reset", {}))

    async def test_two_independent_contenders_keep_answers_and_only_winner_patch(self):
        for stores in ((self.memory, self.memory), (self.disk(), self.disk())):
            with self.subTest(store=type(stores[0]).__name__):
                await stores[0].set(-7, 4, "choose", data={"previous": "kept"})
                barrier = threading.Barrier(2, timeout=8)

                def contender(store, index):
                    barrier.wait()
                    return asyncio.run(store.transition_merge(
                        -7, 4, "choose", "confirm", data={f"patch-{index}": index},
                    ))

                won = await asyncio.gather(*(
                    asyncio.to_thread(contender, store, index) for index, store in enumerate(stores)
                ), return_exceptions=True)
                for result in won:
                    if isinstance(result, BaseException):
                        raise result
                self.assertEqual(sorted(won), [False, True])
                winner = won.index(True)
                self.assertEqual(await stores[1].get(-7, 4), bt.ConversationState(
                    "confirm", {"previous": "kept", f"patch-{winner}": winner},
                ))

    async def test_invalid_input_rejected_before_io_and_no_legacy_fallback(self):
        disk = self.disk()
        for args, data in (
            ((False, 1, None, "next"), None),
            ((-42, 7, "current", "current"), None),
            ((-42, 7, " ", "next"), None),
            ((-42, 7, None, "next"), {"invalid": object()}),
        ):
            with self.assertRaises((ValueError, TypeError)):
                await disk.transition_merge(*args, data=data)
        self.assertFalse(self.path.exists())

        class Legacy:
            get, set, clear, transition = (AsyncMock() for _ in range(4))

        old = Legacy()
        with self.assertRaisesRegex(NotImplementedError, "atomic merging transitions"):
            await bt.BoundState(old, (-42, 7)).transition_merge("first", "next")
        for method in (old.get, old.set, old.clear, old.transition):
            method.assert_not_called()

    async def test_bound_opt_in_calls_custom_store_once_and_checks_boolean(self):
        call = AsyncMock(return_value=1)

        class Custom(bt.MergingTransitionStateStore):
            get, set, clear = (AsyncMock() for _ in range(3))

            async def transition_merge(self, *args, **kwargs):
                return await call(*args, **kwargs)

        state = bt.BoundState(Custom(), (-42, 7))
        with self.assertRaisesRegex(TypeError, r"transition_merge\(\) must return a boolean"):
            await state.transition_merge("first", "next", data={"new": True})
        call.assert_awaited_once_with(-42, 7, "first", "next", data={"new": True})

    async def test_bound_preflight_is_consistent_for_custom_stores(self):
        class Custom(bt.MergingTransitionStateStore):
            get, set, clear = (AsyncMock() for _ in range(3))

            called = AsyncMock(return_value=True)

            async def transition_merge(self, *args, **kwargs):
                return await self.called(*args, **kwargs)

        custom = Custom()
        bound = bt.BoundState(custom, (-42, 7))
        cyclic = {}
        cyclic["bad"] = cyclic
        for expected, destination, patch in (
            ("same", "same", None),
            (" ", "next", None),
            (None, " ", None),
            ("current", "next", {"invalid": object()}),
            ("current", "next", cyclic),
        ):
            with self.assertRaises((ValueError, TypeError)):
                await bound.transition_merge(expected, destination, data=patch)
        with self.assertRaises(TypeError):
            await bt.BoundState(custom, (False, 7)).transition_merge("current", "next")
        custom.called.assert_not_awaited()

    async def test_custom_store_receives_detached_values_before_its_first_wait(self):
        entered = asyncio.Event()
        resume = asyncio.Event()

        class Custom(bt.MergingTransitionStateStore):
            get, set, clear = (AsyncMock() for _ in range(3))

            async def transition_merge(self, chat_id, user_id, expected, new_state, *, data=None):
                entered.set()
                await resume.wait()
                self.received = data
                return True

        custom = Custom()
        bound = bt.BoundState(custom, (-42, 7))
        patch = {"nested": ["initial"]}
        pending = asyncio.create_task(bound.transition_merge("current", "next", data=patch))
        try:
            await asyncio.wait_for(entered.wait(), timeout=3)
            patch["nested"].append("caller-edit")
        finally:
            resume.set()
            await pending
        self.assertTrue(pending.result())
        self.assertEqual(custom.received, {"nested": ["initial"]})
        custom.received["nested"].append("store-edit")
        self.assertEqual(patch, {"nested": ["initial", "caller-edit"]})
