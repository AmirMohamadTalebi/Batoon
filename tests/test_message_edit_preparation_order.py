"""Deferred compatibility regression for edit-preflight evaluation order."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class MessageEditPreparationOrderTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_markup_precedes_bot_attribute_access(self):
        marker = RuntimeError("synthetic bot access")
        reads = []

        class Probe(bt.Message):
            def __getattribute__(self, name):
                if name == "_bot":
                    reads.append(name)
                    raise marker
                return super().__getattribute__(name)

        bot = AsyncMock(spec=bt.Bot)
        message = Probe(8, bt.Chat.from_dict({"id": -42}), None,
                        {"message_id": 8, "chat": {"id": -42}}, bot)
        with self.assertRaisesRegex(ValueError, "reply_markup must be valid UTF-8"):
            await message.edit_reply_markup({"inline_keyboard": [[{"text": "bad\ud800"}]]})
        self.assertEqual(reads, [])
        with self.assertRaises(RuntimeError) as caught:
            await message.edit_reply_markup({"inline_keyboard": []})
        self.assertIs(caught.exception, marker)
        self.assertEqual(reads, ["_bot"])
        self.assertFalse(bot.mock_calls)
