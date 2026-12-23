"""Deferred offline regressions for typed inbound Message.text."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class MessageTextValueTypeTests(unittest.IsolatedAsyncioTestCase):
    async def test_parser_exposes_optional_text_without_weakening_raw_dispatch(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        receive = AsyncMock()
        app.on_message(receive)

        for payload in ({"not": "/help"}, False, 42, ["text"]):
            with self.subTest(payload_type=type(payload)):
                body = {"message_id": 7, "chat": {"id": 42}, "text": payload}
                parsed = bt.Message.from_dict(bot, body)
                self.assertIsNone(parsed.text)
                self.assertIs(parsed.raw["text"], payload)
                with self.assertRaisesRegex(ValueError, "invalid message"):
                    await app.dispatch({"update_id": 1, "message": body})
        receive.assert_not_awaited()

        for payload in (None, "  سلام  "):
            await app.dispatch({"update_id": 1, "message": {
                "message_id": 7, "chat": {"id": 42}, "text": payload,
            }})
            actual = receive.await_args.args[0]
            self.assertEqual(actual.text, payload)
        self.assertEqual(receive.await_count, 2)
        self.assertFalse(bot.mock_calls)

    def test_inbound_text_filters_command_and_raw_retention_keep_existing_semantics(self):
        bot = AsyncMock(spec=bt.Bot)
        malformed = {"message_id": 7, "chat": {"id": 42}, "text": ["/help"]}
        invalid = bt.Message.from_dict(bot, malformed)
        self.assertIsNone(invalid.text)
        self.assertIs(invalid.raw, malformed)
        self.assertEqual(invalid.command_args, "")
        self.assertFalse(bt.filters.text.matches(invalid))

        empty = bt.Message.from_dict(bot, {**malformed, "text": ""})
        self.assertEqual(empty.text, "")
        self.assertTrue(bt.filters.text.matches(empty))
        body = "/search  شمارش کلاس‌ها  "
        command = bt.Message.from_dict(bot, {**malformed, "text": body})
        self.assertEqual(command.text, body)
        self.assertEqual(command.command_args, "شمارش کلاس‌ها")
        self.assertFalse(bot.mock_calls)
