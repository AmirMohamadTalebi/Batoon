import unittest
from dataclasses import FrozenInstanceError, replace
from unittest.mock import AsyncMock

import batoon as bt


class UpdateContextTests(unittest.TestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def test_message_edited_sender_and_coordinates_only(self):
        raw = {
            "message_id": 900009, "chat": {"id": -420042}, "message_thread_id": 330033,
            "from": {"id": 710071}, "forward_from": {"id": 999},
            "reply_to_message": {"message_id": 11, "chat": {"id": -420042}, "from": {"id": 998}},
            "text": "PRIVATE",
        }
        for kind in ("message", "edited_message"):
            context = bt.Update.from_dict(self.bot, {"update_id": 5, kind: raw}).context()
            self.assertEqual(context.kind, kind)
            self.assertEqual((context.sender_id, context.sender_chat_id, context.chat_id, context.message_id,
                              context.thread_id), (710071, None, -420042, 900009, 330033))
            self.assertNotIn("PRIVATE", repr(context))
            self.assertNotIn("710071", repr(context))
            self.assertNotIn("900009", repr(context))
            for sender_chat, expected in (({"id": 88}, 88), (True, None), ({}, None)):
                body = {**raw, "sender_chat": sender_chat}
                context = bt.Update.from_dict(self.bot, {"update_id": 5, kind: body}).context()
                self.assertIsNone(context.sender_id)
                self.assertEqual(context.sender_chat_id, expected)
        self.assertFalse(self.bot.mock_calls)

    def test_callback_clicker_only_attachment_coordinates_and_payer(self):
        attached = {"message_id": 9, "chat": {"id": 42}, "message_thread_id": 3,
                    "from": {"id": 999}, "sender_chat": {"id": 888}}
        callback = {"id": "click", "data": "private", "from": {"id": 8}, "message": attached}
        for body, expected in (
            (callback, (8, None, 42, 9, 3)),
            ({**callback, "message": {}}, (8, None, None, None, None)),
            ({**callback, "from": {"id": True}}, (None, None, 42, 9, 3)),
        ):
            context = bt.Update.from_dict(self.bot, {"update_id": 1, "callback_query": body}).context()
            self.assertEqual(context.kind, "callback_query")
            self.assertEqual((context.sender_id, context.sender_chat_id, context.chat_id, context.message_id,
                              context.thread_id), expected)
        pre = {"id": "pay", "from": {"id": 7}, "currency": "IRR", "total_amount": 10,
               "invoice_payload": "PRIVATE"}
        context = bt.Update.from_dict(self.bot, {"update_id": 1, "pre_checkout_query": pre}).context()
        self.assertEqual((context.kind, context.sender_id), ("pre_checkout_query", 7))
        self.assertEqual((context.sender_chat_id, context.chat_id, context.message_id, context.thread_id),
                         (None, None, None, None))
        self.assertFalse(self.bot.mock_calls)

    def test_native_manual_identity_and_consistency(self):
        body = {"message_id": 9, "chat": {"id": 42}, "text": "sample"}
        message = bt.Message.from_dict(self.bot, body)
        self.assertEqual(bt.Update(5, message, {}).context().message_id, 9)
        self.assertEqual(bt.Update(5, replace(message, update_id=5), {}).context().message_id, 9)
        self.assertEqual(bt.Update(5, message, {"message": body}).context().message_id, 9)
        callback = bt.CallbackQuery("click", "data", {"id": "click"}, self.bot)
        for update in (
            bt.Update(5, None, {}), bt.Update(True, message, {}), bt.Update(5, None, {"message": body}),
            bt.Update(5, message, {"update_id": 6}), bt.Update(5, message, {"update_id": True}),
            bt.Update(5, message, {"update_id": None}), bt.Update(5, message, {"message": dict(body)}),
            bt.Update(5, message, {"message": None}), bt.Update(5, message, {}, callback),
            bt.Update(5, replace(message, update_id=6), {}), bt.Update(5, replace(message, update_id=True), {}),
            bt.Update(5, replace(message, raw={"message_id": 8}), {}),
            bt.Update(5, replace(message, raw={"chat": {"id": 43}}), {}),
            bt.Update(5, replace(message, raw={"chat": None}), {}),
            bt.Update(5, None, {}, replace(callback, raw={"id": "other"})),
            bt.Update(5, None, {}, replace(callback, update_id=6)),
            bt.Update(5, None, {}, replace(callback, id="")),
        ):
            self.assertIsNone(update.context())
        self.assertFalse(self.bot.mock_calls)

    def test_detached_and_frozen(self):
        body = {"message_id": 9, "chat": {"id": 42}, "from": {"id": 8}}
        update = bt.Update.from_dict(self.bot, {"update_id": 5, "message": body})
        context = update.context()
        body["from"]["id"] = 99
        body["message_id"] = 11
        self.assertEqual((context.sender_id, context.message_id), (8, 9))
        self.assertIsNone(update.context())
        with self.assertRaises(FrozenInstanceError):
            context.sender_id = 1
        with self.assertRaises(TypeError):
            bt.UpdateContext()
        with self.assertRaises(TypeError):
            context.__init__()
        with self.assertRaises(TypeError):
            context.__setstate__([])

    def test_custom_event_does_not_invoke_custom_metadata(self):
        class CustomMessage(bt.Message):
            @property
            def sender(self):
                raise AssertionError("custom descriptor called")

        class CustomUpdate(bt.Update):
            @property
            def kind(self):
                raise AssertionError("custom descriptor called")

        message = CustomMessage.from_dict(self.bot, {"message_id": 9, "chat": {"id": 42}})
        self.assertIsNone(bt.Update(5, message, {}).context())
        self.assertIsNone(CustomUpdate(5, None, {}).context())
        self.assertFalse(self.bot.mock_calls)
