"""Deferred reported inline keyboard fixtures."""
import unittest
from unittest.mock import AsyncMock
import batoon as bt


class ReportedInlineKeyboardTests(unittest.TestCase):
    def test_detached_and_fresh(self):
        bot = AsyncMock(spec=bt.Bot)
        markup = {"inline_keyboard": [[{"text": "Yes", "callback_data": "yes"}]]}
        message = bt.Message.from_dict(bot, {"message_id": 8, "chat": {"id": -42}, "reply_markup": markup})
        first = message.inline_keyboard
        second = message.inline_keyboard
        self.assertIsNot(first, second)
        self.assertEqual(first.to_dict(), markup)
        markup["inline_keyboard"][0][0]["text"] = "Changed"
        self.assertEqual(first.to_dict()["inline_keyboard"][0][0]["text"], "Yes")
        self.assertEqual(message.inline_keyboard.to_dict(), markup)
        self.assertEqual(bot.mock_calls, [])

    def test_absence_unsupported_and_empty_distinct(self):
        bot = AsyncMock(spec=bt.Bot)
        for markup in (None, [], {"keyboard": [["x"]]}, {"inline_keyboard": [[{"url": 5}]]},
                       {"inline_keyboard": [], "extra": True}, {"inline_keyboard": [[]]}):
            message = bt.Message.from_dict(bot, {"message_id": 8, "chat": {"id": -42}, "reply_markup": markup})
            self.assertIsNone(message.inline_keyboard)
        empty = bt.Message.from_dict(bot, {"message_id": 8, "chat": {"id": -42}, "reply_markup": {"inline_keyboard": []}})
        self.assertEqual(empty.inline_keyboard.to_dict(), {"inline_keyboard": []})
        self.assertEqual(bot.mock_calls, [])
