"""Deferred offline taking-transition fixtures."""
import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock

import batoon as bt


_MARKER = "synthetic-private-draft"


class TransitionTakeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.directory) / "state.sqlite3"

    def stores(self):
        return (bt.MemoryStateStore(), bt.SQLiteStateStore(self.path, project_key="support"))

    async def test_captures_current_present_values_and_only_those_values(self):
        for store in self.stores():
            state = bt.BoundState(store, (-42, 7))
            await state.set("review", data={"body": "old", "null": None, "zero": 0,
                                            "false": False, "keep": ["retained"]})
            stale = await state.get()
            # Deterministic same-stage writer ordering: current data differs
            # from an earlier separately observed snapshot.
            await state.update_data({"body": {"draft": [_MARKER]}}, expected="review")
            patch = {"receipt": ["queued"]}
            taken = await state.transition_take("review", "queued",
                                                remove=("body", "null", "zero", "false", "absent", "body"),
                                                data=patch)
            self.assertIsInstance(taken, bt.TakenStateData)
            self.assertEqual(stale.data["body"], "old")
            expected = {"body": {"draft": [_MARKER]}, "null": None, "zero": 0, "false": False}
            self.assertEqual(taken.values, expected)
            self.assertIs(taken.values["false"], False)
            self.assertIs(type(taken.values["zero"]), int)
            self.assertNotIn(_MARKER, repr(taken))
            detached = taken.values
            detached["body"]["draft"].append("local")
            patch["receipt"].append("local")
            self.assertEqual(taken.values, expected)
            self.assertEqual(await state.get(), bt.ConversationState("queued",
                                                                    {"keep": ["retained"], "receipt": ["queued"]}))
            self.assertIsNone(await state.transition_take("review", "done", remove=("keep",)))
            empty = await state.transition_take("queued", "done", remove=("absent",))
            self.assertIsInstance(empty, bt.TakenStateData)
            self.assertEqual(empty.values, {})
            self.assertIsNone(await bt.BoundState(store, (-42, 8)).transition_take("review", "done", remove=("x",)))

    async def test_competing_takes_and_prune_share_stage_guard(self):
        memory = bt.MemoryStateStore()
        for first_store, second_store in ((memory, memory), (bt.SQLiteStateStore(self.path, project_key="race"),
                                                             bt.SQLiteStateStore(self.path, project_key="race"))):
            first = bt.BoundState(first_store, (42, 7))
            second = bt.BoundState(second_store, (42, 7))
            await first.set("review", data={"body": _MARKER, "keep": 1})
            results = await asyncio.gather(
                first.transition_take("review", "queue-a", remove=("body",)),
                second.transition_take("review", "queue-b", remove=("body",)),
            )
            self.assertEqual(sum(result is not None for result in results), 1)
            winner = 0 if results[0] is not None else 1
            self.assertEqual(results[winner].values, {"body": _MARKER})
            self.assertEqual(await first.get(), bt.ConversationState("queue-a" if winner == 0 else "queue-b", {"keep": 1}))
            await first.set("review", data={"body": _MARKER, "keep": 2})
            take, prune = await asyncio.gather(
                first.transition_take("review", "queue-a", remove=("body",)),
                second.transition_prune("review", "queue-b", remove=("body",)),
            )
            self.assertEqual(int(take is not None) + int(prune), 1)
            self.assertEqual(await second.get(), bt.ConversationState("queue-b" if prune else "queue-a", {"keep": 2}))

    async def test_sqlite_reopen_and_project_chat_user_isolation(self):
        keys = (("support", -42, 7), ("other", -42, 7), ("support", -43, 7), ("support", -42, 8))
        for project, chat, user in keys:
            await bt.SQLiteStateStore(self.path, project_key=project).set(chat, user, "review", data={"body": _MARKER})
        primary = bt.SQLiteStateStore(self.path, project_key="support")
        receipt = await primary.transition_take(-42, 7, "review", "queued", remove=("body",))
        self.assertEqual(receipt.values, {"body": _MARKER})
        self.assertEqual(await bt.SQLiteStateStore(self.path, project_key="support").get(-42, 7),
                         bt.ConversationState("queued", {}))
        for project, chat, user in keys[1:]:
            self.assertEqual(await bt.SQLiteStateStore(self.path, project_key=project).get(chat, user),
                             bt.ConversationState("review", {"body": _MARKER}))

    async def test_invalid_args_before_worker_and_adapter(self):
        for store in self.stores():
            state = bt.BoundState(store, (-42, 7))
            for expected, stage, remove, data in (
                (None, "done", ("x",), None), ("review", "review", ("x",), None),
                ("review", "done", (), None), ("review", "done", ["x"], None),
                ("review", "done", (True,), None), ("review", "done", ("\ud800",), None),
                ("review", "done", (_MARKER,), {_MARKER: 1}),
                ("review", "done", ("x",), {"y": object()}),
            ):
                with self.assertRaises((TypeError, ValueError)) as caught:
                    await state.transition_take(expected, stage, remove=remove, data=data)
                self.assertNotIn(_MARKER, str(caught.exception))
            with self.assertRaises(ValueError):
                await store.transition_take(-42, 7, "review", "done", remove=("x",), data={"x": 1})
        self.assertFalse(self.path.exists())

    async def test_custom_snapshots_and_invalid_receipt_no_read_or_retry(self):
        class Legacy:
            get, set, clear, transition_prune = (AsyncMock() for _ in range(4))

        with self.assertRaises(NotImplementedError):
            await bt.BoundState(Legacy(), (42, 7)).transition_take("review", "done", remove=("body",))
        for operation in (Legacy.get, Legacy.set, Legacy.clear, Legacy.transition_prune):
            operation.assert_not_awaited()

        entered, resume = asyncio.Event(), asyncio.Event()
        dispatch = AsyncMock(return_value=bt.TakenStateData({"body": [_MARKER]}))

        class Custom(bt.TakingTransitionStateStore):
            get, set, clear = (AsyncMock() for _ in range(3))

            async def transition_take(self, chat_id, user_id, expected, new_state, *, remove, data=None):
                entered.set()
                await resume.wait()
                return await dispatch(chat_id, user_id, expected, new_state, remove=remove, data=data)

        state = bt.BoundState(Custom(), (42, 7))
        with self.assertRaises(ValueError):
            await state.transition_take("review", "done", remove=("body",), data={"body": 1})
        self.assertFalse(entered.is_set())
        patch = {"queued": [True]}
        pending = asyncio.create_task(state.transition_take("review", "done", remove=("body",), data=patch))
        try:
            await asyncio.wait_for(entered.wait(), 3)
            patch["queued"].append(False)
        finally:
            resume.set()
        result = await pending
        self.assertIsNot(result, dispatch.return_value)
        self.assertEqual(result.values, {"body": [_MARKER]})
        dispatch.assert_awaited_once_with(42, 7, "review", "done", remove=("body",), data={"queued": [True]})
        for invalid in (False, _MARKER, bt.TakenStateData({_MARKER: 1}), object.__new__(bt.TakenStateData)):
            dispatch.reset_mock()
            dispatch.return_value = invalid
            with self.assertRaises((TypeError, ValueError)) as caught:
                await state.transition_take("review", "done", remove=("body",))
            self.assertNotIn(_MARKER, str(caught.exception))
            dispatch.assert_awaited_once()
        for op in (Custom.get, Custom.set, Custom.clear):
            op.assert_not_awaited()

    def test_receipt_constructor_detached_and_reentry_guard(self):
        original = {"body": [_MARKER]}
        receipt = bt.TakenStateData(original)
        original["body"].append("updated")
        self.assertEqual(receipt.values, {"body": [_MARKER]})
        for attempted in ({"body": "new"}, {"body": object()}):
            with self.assertRaises(TypeError):
                receipt.__init__(attempted)
        with self.assertRaises(TypeError):
            receipt.__setstate__(["private"])
        self.assertEqual(receipt.values, {"body": [_MARKER]})
        self.assertNotIn(_MARKER, repr(receipt))
