"""Local compare-by-name transitions. No networking or external effects."""
import asyncio
from contextlib import closing
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import batoon as bt


class TransitionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "state.db"
        self.memory = bt.MemoryStateStore()
        self.disk = self.sqlite()

    def sqlite(self, key="sample"):
        return bt.SQLiteStateStore(self.path, project_key=key)

    async def test_name_compare_create_replace_snapshot_and_aba(self):
        for store in (self.memory, self.disk):
            with self.subTest(store=type(store).__name__):
                gate = bt.BoundState(store, (-3, 1))
                data = {"tags": ["اول"]}
                self.assertFalse(await gate.transition("missing", "next"))
                self.assertIsNone(await gate.get())
                self.assertTrue(await gate.transition(None, "اول", data=data))
                data["tags"].append("changed")
                self.assertFalse(await gate.transition(None, "other"))
                self.assertFalse(await gate.transition("wrong", "next", data={"unrelated": True}))
                self.assertEqual(await gate.get(), bt.ConversationState("اول", {"tags": ["اول"]}))
                await gate.set("اول", data={"revision": 2})
                self.assertTrue(await gate.transition("اول", "done"))  # expected name, not revision
                self.assertEqual(await gate.get(), bt.ConversationState("done", {}))
                await gate.set("اول")  # the same name can be entered again
                self.assertTrue(await gate.transition("اول", "done"))
                self.assertTrue(await gate.clear())
                self.assertTrue(await gate.transition(None, "first"))

    async def test_independent_competing_creates_and_moves_have_one_winner(self):
        for stores in ((self.memory, self.memory), (self.sqlite(), self.sqlite())):
            async def race(expected, target):
                barrier = threading.Barrier(2, timeout=8)
                def contender(store, value):
                    barrier.wait()
                    return asyncio.run(store.transition(7, 4, expected, target, data={"winner": value}))
                won = await asyncio.gather(*(asyncio.to_thread(contender, s, n) for n, s in enumerate(stores)))
                self.assertEqual(sorted(won), [False, True])
                return won.index(True)
            first = await race(None, "created")
            self.assertEqual((await stores[1].get(7, 4)).data, {"winner": first})
            second = await race("created", "moved")
            reader = self.sqlite() if isinstance(stores[0], bt.SQLiteStateStore) else stores[0]
            self.assertEqual(await reader.get(7, 4), bt.ConversationState("moved", {"winner": second}))

    async def test_start_if_missing_keeps_an_existing_conversation_untouched(self):
        for stores in ((self.memory, self.memory), (self.sqlite(), self.sqlite())):
            first, second = (bt.BoundState(store, (23, 40)) for store in stores)
            results = await asyncio.gather(
                first.start_if_missing("first", data={"answer": 0}),
                second.start_if_missing("second", data={"answer": 1}),
            )
            self.assertEqual(sorted(results), [False, True])
            index = results.index(True)
            expected = bt.ConversationState(("first", "second")[index], {"answer": index})
            self.assertEqual(await first.get(), expected)
            self.assertFalse(await second.start_if_missing("restart", data={"answer": 2}))
            self.assertEqual(await second.get(), expected)

        legacy = AsyncMock(spec=bt.StateStore)
        with self.assertRaisesRegex(NotImplementedError, "atomic"):
            await bt.BoundState(legacy, (23, 40)).start_if_missing("first")
        self.assertEqual(legacy.mock_calls, [])

    async def test_namespaces_and_validation_before_io(self):
        for store in (self.memory, self.disk):
            for expected, target, data in ((False, "next", {}), ("", "next", {}),
                                         (None, "  ", {}), ("same", "same", {}), (None, "ok", {"v": set()})):
                with self.assertRaises((TypeError, ValueError)):
                    await store.transition(4, 5, expected, target, data=data)
            with self.assertRaises(TypeError):
                await store.transition(True, 5, None, "ok")
        self.assertFalse(self.path.exists())
        for project, user, chat in (("a", 4, 7), ("A", 4, 7), ("a", 5, 7), ("a", 4, 9)):
            self.assertTrue(await self.sqlite(project).transition(chat, user, None, "created"))
        self.assertTrue(await self.sqlite("a").transition(7, 4, "created", "done"))
        for project, user, chat in (("A", 4, 7), ("a", 5, 7), ("a", 4, 9)):
            self.assertEqual((await self.sqlite(project).get(chat, user)).state, "created")

    async def test_legacy_store_not_called_and_explicit_custom_capability(self):
        class Legacy:
            def __init__(self):
                self.get, self.set, self.clear, self.transition = (AsyncMock() for _ in range(4))

        old = Legacy()
        bound = bt.BoundState(old, (4, 7))
        with self.assertRaisesRegex(NotImplementedError, "atomic"):
            await bound.transition("expected", "target")
        for f in (old.get, old.set, old.clear, old.transition):
            f.assert_not_awaited()

        class OptIn(bt.TransitionStateStore):
            get, set, clear = old.get, old.set, old.clear
            async def transition(self, chat_id, user_id, expected, new_state, *, data=None):
                return await old.transition(chat_id, user_id, expected, new_state, data=data)
        old.transition.return_value = False
        self.assertFalse(await bt.BoundState(OptIn(), (4, 7)).transition("old", "new", data={"v": 1}))
        old.transition.assert_awaited_once_with(4, 7, "old", "new", data={"v": 1})

    async def test_app_bound_transition_uses_event_chat_and_sender_without_bot_io(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot, state_store=self.disk)
        seen = []

        @app.on_message
        async def receive(message):
            seen.append(await app.state_for(message).transition(None, "started"))

        for uid in (1, 2):
            await app.dispatch({"update_id": uid, "message": {
                "message_id": uid, "chat": {"id": -7}, "from": {"id": 19}, "text": "شروع",
            }})
        self.assertEqual(seen, [True, False])
        self.assertEqual(await self.sqlite().get(-7, 19), bt.ConversationState("started", {}))
        self.assertIsNone(await self.sqlite().get(-7, 20))
        self.assertFalse(bot.mock_calls)

    async def test_bound_replacement_writes_snapshot_nested_values_before_custom_store_wait(self):
        class Legacy:
            get, clear = AsyncMock(), AsyncMock()

            def __init__(self):
                self.entered, self.resume = asyncio.Event(), asyncio.Event()
                self.calls = []

            async def set(self, chat_id, user_id, state, *, data=None):
                self.entered.set()
                await self.resume.wait()
                self.calls.append((chat_id, user_id, state, data))

        class OptIn(Legacy, bt.TransitionStateStore):
            async def transition(self, chat_id, user_id, expected, new_state, *, data=None):
                self.entered.set()
                await self.resume.wait()
                self.calls.append((chat_id, user_id, expected, new_state, data))
                return True

        for store, operation, args, expected_call in (
            (Legacy(), "set", ("waiting",), (4, 7, "waiting")),
            (OptIn(), "transition", (None, "waiting"), (4, 7, None, "waiting")),
        ):
            with self.subTest(operation=operation):
                bound = bt.BoundState(store, (4, 7))
                write = getattr(bound, operation)
                data = {"answers": ["original"]}
                pending = asyncio.create_task(write(*args, data=data))
                try:
                    await asyncio.wait_for(store.entered.wait(), timeout=3)
                    data["answers"].append("for another form")
                finally:
                    store.resume.set()
                    result = await pending
                self.assertIs(result, True if operation == "transition" else None)
                self.assertEqual(store.calls, [(*expected_call, {"answers": ["original"]})])
                store.calls[0][-1]["answers"].append("backend edit")
                self.assertEqual(data, {"answers": ["original", "for another form"]})
                await write(*args)
                await write(*args, data={})
                self.assertEqual(store.calls[-2:], [(*expected_call, None), (*expected_call, {})])

    async def test_sqlite_corrupt_payload_never_replaced_on_compare(self):
        await self.disk.set(4, 5, "old")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE batoon_conversation_state_v1 SET data='not-json'")
        with self.assertRaisesRegex(ValueError, "Stored conversation state is invalid"):
            await self.disk.transition(4, 5, "old", "new")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT state,data FROM batoon_conversation_state_v1").fetchall(),
                             [("old", "not-json")])

    async def test_sqlite_cancelled_waiter_does_not_imply_rollback(self):
        committed, release, done = (threading.Event() for _ in range(3))
        actual = self.disk._transition
        def delayed(*args):
            try:
                result = actual(*args)
                committed.set()
                if not release.wait(8):
                    raise TimeoutError("gate")
                return result
            finally:
                done.set()
        with patch.object(self.disk, "_transition", side_effect=delayed):
            task = asyncio.create_task(self.disk.transition(7, 4, None, "done"))
            try:
                self.assertTrue(await asyncio.to_thread(committed.wait, 5))
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            finally:
                release.set()
                self.assertTrue(await asyncio.to_thread(done.wait, 5))
        self.assertEqual((await self.sqlite().get(7, 4)).state, "done")
        self.assertFalse(await self.sqlite().transition(7, 4, None, "done"))
