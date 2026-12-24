"""One-read conversation queries with precise missing and falsy semantics."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, call

import batoon as bt


class StateReadConvenienceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "conversations.db"

    async def test_get_only_protocol_store_receives_one_read_and_never_mutates(self):
        store = AsyncMock(spec=bt.StateStore)
        state = bt.BoundState(store, (-42, 7))
        store.get.return_value = bt.ConversationState("waiting", {"priority": 0})
        self.assertTrue(await state.is_stage("waiting"))
        self.assertEqual(await state.data_value("priority", default=9), 0)
        self.assertEqual(store.mock_calls, [call.get(-42, 7), call.get(-42, 7)])

        store.get.return_value = None
        self.assertFalse(await state.is_stage("waiting"))
        self.assertIsNone(await state.data_value("priority"))
        self.assertEqual(store.get.await_count, 4)
        store.set.assert_not_awaited()
        store.clear.assert_not_awaited()

    async def test_current_stage_reads_once_and_keeps_exact_saved_name(self):
        store = AsyncMock(spec=bt.StateStore)
        state = bt.BoundState(store, (42, 7))
        store.get.return_value = None
        self.assertIsNone(await state.current_stage())
        store.get.return_value = bt.ConversationState("انتظار ", {"count": 0})
        self.assertEqual(await state.current_stage(), "انتظار ")
        self.assertEqual(store.mock_calls, [call.get(42, 7)] * 2)
        store.get.return_value = bt.ConversationState("", {})
        with self.assertRaisesRegex(ValueError, "invalid ConversationState"):
            await state.current_stage()
        self.assertEqual(store.mock_calls, [call.get(42, 7)] * 3)

    async def test_invalid_key_or_stage_does_not_read_existing_legacy_store(self):
        store = AsyncMock(spec=bt.StateStore)
        state = bt.BoundState(store, (42, 7))
        for name, error in ((None, TypeError), (False, TypeError), (" ", ValueError),
                            ("private-stage\ud800", ValueError)):
            with self.subTest(name=name), self.assertRaises(error) as caught:
                await state.is_stage(name)
            self.assertNotIn("private-stage", str(caught.exception))
        for key, error in ((False, TypeError), (4, TypeError), ("private-key\ud800", ValueError)):
            with self.subTest(key=key), self.assertRaises(error) as caught:
                await state.data_value(key)
            self.assertNotIn("private-key", str(caught.exception))
        self.assertEqual(store.mock_calls, [])

    async def test_excessively_nested_state_rejection_has_no_original_error_context(self):
        value = "synthetic-private-state"
        for _ in range(sys.getrecursionlimit() + 10):
            value = [value]
        for store in (bt.MemoryStateStore(), bt.SQLiteStateStore(self.path, project_key="state-fixture")):
            state = bt.BoundState(store, (42, 7))
            await state.set("waiting", data={"count": 1})
            for operation in (lambda: state.set("new", data={"nested": value}),
                              lambda: state.update_data({"nested": value}),
                              lambda: state.transition("waiting", "new", data={"nested": value})):
                with self.assertRaisesRegex(ValueError, "nested too deeply") as caught:
                    await operation()
                self.assertIsNone(caught.exception.__context__)
                self.assertIsNone(caught.exception.__cause__)
                self.assertEqual(await state.get(), bt.ConversationState("waiting", {"count": 1}))

    async def test_builtin_stores_preserve_exact_stages_missing_falsy_and_detached_data(self):
        missing = object()
        for store in (bt.MemoryStateStore(), bt.SQLiteStateStore(self.path, project_key="state-fixture")):
            with self.subTest(store=type(store).__name__):
                state = bt.BoundState(store, (42, 7))
                self.assertFalse(await state.is_stage("waiting"))
                self.assertIs(await state.data_value("absent", default=missing), missing)
                self.assertIsNone(await state.get())
                original = {"zero": 0, "false": False, "empty": "", "none": None, "": "empty-key",
                            "nested": {"enabled": True}}
                await state.set("waiting", data=original)
                self.assertTrue(await state.is_stage("waiting"))
                self.assertFalse(await state.is_stage("Waiting"))
                self.assertFalse(await state.is_stage("waiting "))
                self.assertEqual(await state.data_value("zero", default=9), 0)
                self.assertIs(await state.data_value("false", default=missing), False)
                self.assertEqual(await state.data_value("empty", default="fallback"), "")
                self.assertIsNone(await state.data_value("none", default=missing))
                self.assertEqual(await state.data_value("", default=missing), "empty-key")
                self.assertIs(await state.data_value("absent", default=missing), missing)
                data = await state.data_value("nested")
                data["enabled"] = False
                self.assertEqual(await state.get(), bt.ConversationState("waiting", original))

    async def test_has_data_key_reads_once_and_distinguishes_null_from_absence(self):
        store = AsyncMock(spec=bt.StateStore)
        state = bt.BoundState(store, (42, 7))
        store.get.return_value = None
        self.assertFalse(await state.has_data_key("optional"))
        store.get.return_value = bt.ConversationState("waiting", {"optional": None, "": False})
        self.assertTrue(await state.has_data_key("optional"))
        self.assertTrue(await state.has_data_key(""))
        self.assertFalse(await state.has_data_key("Optional"))
        self.assertFalse(await state.has_data_key("missing"))
        before = store.get.await_count
        for key in (False, 1, "private-key\ud800"):
            with self.assertRaises((TypeError, ValueError)) as caught:
                await state.has_data_key(key)
            self.assertNotIn("private-key", str(caught.exception))
        self.assertEqual(before, 5)
        self.assertEqual(store.mock_calls, [call.get(42, 7)] * 5)

    async def test_data_values_reads_one_snapshot_and_omits_only_missing_keys(self):
        store = AsyncMock(spec=bt.StateStore)
        state = bt.BoundState(store, (42, 7))
        store.get.return_value = None
        self.assertEqual(await state.data_values("priority", "subject"), {})
        store.get.return_value = bt.ConversationState("waiting", {
            "priority": 0, "subject": None, "visible": False, "internal": "hidden",
        })
        result = await state.data_values("subject", "priority", "visible", "missing", "subject")
        self.assertEqual(result, {"subject": None, "priority": 0, "visible": False})
        self.assertEqual(list(result), ["subject", "priority", "visible"])
        self.assertEqual(store.mock_calls, [call.get(42, 7)] * 2)
        for keys in ((), ("priority", False), ("priority", "bad\ud800")):
            with self.assertRaises((ValueError, TypeError)):
                await state.data_values(*keys)
        self.assertEqual(store.mock_calls, [call.get(42, 7)] * 2)
        store.set.assert_not_awaited()
        store.clear.assert_not_awaited()

    async def test_is_any_stage_checks_exact_names_in_one_read(self):
        store = AsyncMock(spec=bt.StateStore)
        state = bt.BoundState(store, (42, 7))
        store.get.return_value = None
        self.assertFalse(await state.is_any_stage("waiting", "review"))
        store.get.return_value = bt.ConversationState("review", {"priority": 0})
        self.assertTrue(await state.is_any_stage("waiting", "review"))
        self.assertFalse(await state.is_any_stage("Review", "review "))
        self.assertEqual(store.mock_calls, [call.get(42, 7)] * 3)
        for names in ((), ("review", ""), ("review", False), ("review", "private\ud800")):
            with self.assertRaises((ValueError, TypeError)):
                await state.is_any_stage(*names)
        self.assertEqual(store.mock_calls, [call.get(42, 7)] * 3)
        store.set.assert_not_awaited()
        store.clear.assert_not_awaited()

    async def test_bound_peek_requires_explicit_capability_and_does_not_initialize(self):
        for store in (bt.MemoryStateStore(), bt.SQLiteStateStore(self.path, project_key="state-fixture")):
            state = bt.BoundState(store, (42, 7))
            self.assertIsNone(await state.peek())
            self.assertFalse(self.path.exists())
            await state.set("waiting", data={"priority": 0})
            self.assertEqual(await state.peek(), bt.ConversationState("waiting", {"priority": 0}))

        legacy = AsyncMock(spec=bt.StateStore)
        with self.assertRaisesRegex(NotImplementedError, "without initialization"):
            await bt.BoundState(legacy, (42, 7)).peek()
        self.assertEqual(legacy.mock_calls, [])

        class OptIn(bt.InspectingStateStore):
            get, set, clear = legacy.get, legacy.set, legacy.clear
            async def peek(self, chat_id, user_id):
                return bt.ConversationState("", {})

        with self.assertRaisesRegex(ValueError, "invalid ConversationState"):
            await bt.BoundState(OptIn(), (42, 7)).peek()

    async def test_store_read_errors_propagate_instead_of_becoming_missing(self):
        store = AsyncMock(spec=bt.StateStore)
        state = bt.BoundState(store, (42, 7))
        error = ValueError("Stored conversation state is invalid.")
        store.get.side_effect = error
        for run in (lambda: state.is_stage("waiting"), lambda: state.data_value("priority", default=0),
                    lambda: state.has_data_key("priority")):
            with self.assertRaises(ValueError) as caught:
                await run()
            self.assertIs(caught.exception, error)
        self.assertEqual(store.mock_calls, [call.get(42, 7)] * 3)
