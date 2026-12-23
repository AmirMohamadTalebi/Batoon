"""Local update discrimination is not routing, authentication, or acknowledgement."""

from itertools import combinations
import unittest
from unittest.mock import AsyncMock

import batoon as bt


MESSAGE = {"message_id": 9, "chat": {"id": 42}, "text": "synthetic-body"}
PRE_CHECKOUT = {"id": "synthetic-query", "from": {"id": 7}, "currency": "IRR", "total_amount": 10,
                "invoice_payload": "opaque-synthetic"}
KNOWN = {
    "message": MESSAGE,
    "edited_message": MESSAGE,
    "callback_query": {"id": "synthetic-button", "data": "synthetic-payload"},
    "pre_checkout_query": PRE_CHECKOUT,
}


class UpdateKindTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    async def test_known_types_and_unknown_extras_keep_raw_without_side_effects(self):
        for kind, body in KNOWN.items():
            with self.subTest(kind=kind):
                raw = {"update_id": 5, **dict.fromkeys(KNOWN, None), kind: body,
                       "future-event": {"value": "synthetic-future"}}
                update = bt.Update.from_dict(self.bot, raw)
                self.assertEqual(update.kind, kind)
                self.assertIs(update.raw, raw)
        raw = {"update_id": 0, "message": None, "future-event": {"private": "body"}}
        unknown = bt.Update.from_dict(self.bot, raw)
        self.assertEqual(unknown.kind, "unknown")
        self.assertIs(unknown.raw, raw)
        self.assertEqual(bt.Update(0, None, {}).kind, "unknown")
        self.assertFalse(self.bot.mock_calls)

    async def test_mixed_known_lanes_stay_invalid_and_dispatch_remains_fail_closed(self):
        callbacks = [AsyncMock() for _ in KNOWN]
        for register, handler in zip((self.app.on_message, self.app.on_edited_message, self.app.on_callback,
                                      self.app.on_pre_checkout_query), callbacks):
            register(handler)
        for left, right in combinations(KNOWN, 2):
            raw = {"update_id": 5, left: KNOWN[left], right: KNOWN[right]}
            update = bt.Update.from_dict(self.bot, raw)
            with self.subTest(left=left, right=right):
                self.assertEqual(update.kind, "invalid")
                with self.assertRaisesRegex(ValueError, "multiple"):
                    await self.app.dispatch(update)
        message = bt.Message.from_dict(self.bot, MESSAGE)
        raw_conflict = bt.Update(5, message, {"callback_query": {"id": "also-here"}})
        self.assertEqual(raw_conflict.kind, "invalid")
        with self.assertRaisesRegex(ValueError, "multiple"):
            await self.app.dispatch(raw_conflict)
        for handler in callbacks:
            handler.assert_not_awaited()
        self.assertFalse(self.bot.mock_calls)

    async def test_invalid_is_distinct_from_unknown_and_manual_typed_updates_keep_shape(self):
        self.assertEqual(bt.Update(False, None, {}).kind, "invalid")
        self.assertEqual(bt.Update(5, None, {"message": MESSAGE}).kind, "invalid")
        self.assertEqual(bt.Update.from_dict(self.bot, {"update_id": 5, "message": None,
                                                       "edited_message": {"message_id": 9}}).kind, "invalid")
        invalid_callback = bt.CallbackQuery.from_dict(self.bot, {"id": 40, "data": []})
        self.assertEqual(bt.Update(5, None, {}, invalid_callback).kind, "invalid")
        invalid_message = bt.Message.from_dict(self.bot, {**MESSAGE, "chat": {"id": False}})
        self.assertEqual(bt.Update(5, invalid_message, {}).kind, "invalid")
        valid_message = bt.Message.from_dict(self.bot, MESSAGE)
        callback = bt.CallbackQuery("", None, {}, self.bot)
        self.assertEqual(bt.Update(5, valid_message, {}).kind, "message")
        self.assertEqual(bt.Update(5, None, {}, edited_message=valid_message).kind, "edited_message")
        self.assertEqual(bt.Update(5, None, {}, callback).kind, "callback_query")
        self.assertFalse(self.bot.mock_calls)

    async def test_non_mapping_typed_message_data_is_invalid_before_handlers(self):
        message = bt.Message(9, bt.Chat(42), "/help", ["PRIVATE-MARKER"], self.bot)
        command, edited = AsyncMock(), AsyncMock()
        self.app.command("help")(command)
        self.app.on_edited_message(edited)

        for event in (bt.Update(5, message, {}), bt.Update(5, None, {}, edited_message=message)):
            self.assertEqual(event.kind, "invalid")
            with self.assertRaisesRegex(ValueError, "Cannot dispatch an invalid message") as caught:
                await self.app.dispatch(event)
            self.assertNotIn("PRIVATE-MARKER", str(caught.exception))

        command.assert_not_awaited()
        edited.assert_not_awaited()
        self.assertFalse(self.bot.mock_calls)

    async def test_kind_does_not_rebind_or_authorize_events(self):
        other = AsyncMock(spec=bt.Bot)
        handler = AsyncMock()
        self.app.on_message(handler)
        foreign = bt.Update.from_dict(other, {"update_id": 7, "message": MESSAGE})
        self.assertEqual(foreign.kind, "message")
        with self.assertRaisesRegex(ValueError, "different Bot"):
            await self.app.dispatch(foreign)
        handler.assert_not_awaited()
        unowned = bt.Update(8, None, {"pre_checkout_query": PRE_CHECKOUT})
        self.assertEqual(unowned.kind, "pre_checkout_query")
        with self.assertRaisesRegex(ValueError, "no owner"):
            await self.app.dispatch(unowned)
        self.assertFalse(self.bot.mock_calls)
        self.assertFalse(other.mock_calls)
