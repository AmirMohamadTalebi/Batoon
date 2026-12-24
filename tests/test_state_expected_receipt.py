"""Deferred checks for expected-stage consistency of data-only store receipts."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


_MARKER = "synthetic-private-stage-marker"


class CustomStore(bt.UpdatingStateStore, bt.RemovingStateStore, bt.InspectingStateStore):
    def __init__(self):
        self.update = AsyncMock()
        self.remove = AsyncMock()
        self.read = AsyncMock()
        self.inspect = AsyncMock()
        self.set = AsyncMock()
        self.clear = AsyncMock()

    async def get(self, chat_id, user_id):
        return await self.read(chat_id, user_id)

    async def peek(self, chat_id, user_id):
        return await self.inspect(chat_id, user_id)

    async def update_data(self, chat_id, user_id, data, *, expected=None):
        return await self.update(chat_id, user_id, data, expected=expected)

    async def remove_data(self, chat_id, user_id, *keys, expected=None):
        return await self.remove(chat_id, user_id, *keys, expected=expected)


class ExpectedStageReceiptTests(unittest.IsolatedAsyncioTestCase):
    def setup_store(self):
        store = CustomStore()
        return store, bt.BoundState(store, (-42, 7))

    async def test_valid_but_contradictory_stage_rejected_once_without_read_or_retry(self):
        for operation in ("update_data", "remove_data"):
            store, bound = self.setup_store()
            mock = store.update if operation == "update_data" else store.remove
            mock.return_value = bt.ConversationState(_MARKER, {"private": _MARKER})
            args = ({"count": 1},) if operation == "update_data" else ("phone", "email")
            with self.assertRaisesRegex(ValueError, operation + r"\(\).*outside the expected stage") as caught:
                await getattr(bound, operation)(*args, expected="waiting")
            self.assertNotIn(_MARKER, str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
            mock.assert_awaited_once_with(-42, 7, *args, expected="waiting")
            for other in (store.read, store.inspect, store.set, store.clear):
                other.assert_not_awaited()

    async def test_matching_identity_none_and_unconditional_result_preserved(self):
        for operation in ("update_data", "remove_data"):
            store, bound = self.setup_store()
            mock = store.update if operation == "update_data" else store.remove
            args = ({"count": 1},) if operation == "update_data" else ("phone",)
            matching = bt.ConversationState("waiting", {"count": 1})
            mock.return_value = matching
            self.assertIs(await getattr(bound, operation)(*args, expected="waiting"), matching)
            mock.assert_awaited_once_with(-42, 7, *args, expected="waiting")
            mock.reset_mock()
            mock.return_value = None
            self.assertIsNone(await getattr(bound, operation)(*args, expected="waiting"))
            mock.assert_awaited_once_with(-42, 7, *args, expected="waiting")
            mock.reset_mock()
            arbitrary = bt.ConversationState("other-stage", {})
            mock.return_value = arbitrary
            self.assertIs(await getattr(bound, operation)(*args), arbitrary)
            mock.assert_awaited_once_with(-42, 7, *args, expected=None)
            store.read.return_value = arbitrary
            store.inspect.return_value = arbitrary
            self.assertIs(await bound.get(), arbitrary)
            self.assertIs(await bound.peek(), arbitrary)

    async def test_invalid_result_shape_keeps_existing_error_precedence(self):
        for operation in ("update_data", "remove_data"):
            store, bound = self.setup_store()
            mock = store.update if operation == "update_data" else store.remove
            args = ({"count": 1},) if operation == "update_data" else ("phone",)
            for invalid in (False, {"state": "other-stage"}, bt.ConversationState("", {}),
                            bt.ConversationState("other-stage", {"private": object()})):
                mock.return_value = invalid
                expected_error = TypeError if not isinstance(invalid, bt.ConversationState) else ValueError
                expected_message = "must return a ConversationState or None" if expected_error is TypeError else "invalid ConversationState"
                with self.assertRaisesRegex(expected_error, expected_message) as caught:
                    await getattr(bound, operation)(*args, expected="waiting")
                self.assertNotIn("outside the expected stage", str(caught.exception))
            self.assertEqual(mock.await_count, 4)
            store.read.assert_not_awaited()

    async def test_native_memory_matching_and_nonmatching_operations_unchanged(self):
        bound = bt.BoundState(bt.MemoryStateStore(), (-42, 7))
        await bound.set("waiting", data={"phone": "synthetic"})
        self.assertIsNone(await bound.update_data({"count": 2}, expected="other-stage"))
        self.assertEqual(await bound.update_data({"count": 2}, expected="waiting"),
                         bt.ConversationState("waiting", {"phone": "synthetic", "count": 2}))
        self.assertIsNone(await bound.remove_data("phone", expected="other-stage"))
        self.assertEqual(await bound.remove_data("phone", expected="waiting"),
                         bt.ConversationState("waiting", {"count": 2}))
