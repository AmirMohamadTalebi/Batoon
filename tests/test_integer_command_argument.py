"""Deferred offline coverage of parsing one numeric command argument."""

import unittest
from unittest.mock import AsyncMock

import batoon as bt


class IntegerCommandArgumentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, text):
        return bt.Message(7, bt.Chat(5, "private"), text, {}, self.bot)

    def test_accepts_signed_decimal_and_localized_digits(self):
        for text, expected in (
            ("/item 7", 7), ("/item ۱۲۳", 123), ("/item +۰۰۷", 7),
            ("/item -٤٢", -42), ("/item -0", 0), ("/item   42  ", 42),
            ("/item@Other_Bot 42", 42), ("/docs/item 42", 42),
            ("/item " + "9" * 64, 10**64 - 1),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.message(text).command_int_arg(), expected)
        self.assertFalse(self.bot.mock_calls)

    def test_missing_invalid_multiple_or_oversized_arguments_return_none(self):
        for text in (
            None, "", "123", " /item 42", "/item", "/item  ", "/ 42", "/@bot 42",
            "/item@ 42", "/item@bot/name 42", "/item +", "/item -", "/item 1 2",
            "/item + 1", "/item --1", "/item −1", "/item 1_000", "/item 2.5",
            "/item 1e3", "/item ²", "/item Ⅳ", "/item 1,000",
            "/item +۱۲۳\u200b", "/item " + "9" * 65, "/item " + "0" * 5000,
        ):
            with self.subTest():
                self.assertIsNone(self.message(text).command_int_arg())
        self.assertFalse(self.bot.mock_calls)

    def test_bounds_checked_even_when_argument_absent(self):
        for options in ({"minimum": False}, {"maximum": True}, {"minimum": "1"}, {"maximum": 9.0}):
            with self.subTest(options=options), self.assertRaisesRegex(TypeError, "bounds"):
                self.message("/item").command_int_arg(**options)
        with self.assertRaisesRegex(ValueError, "minimum cannot exceed"):
            self.message("/item").command_int_arg(minimum=10, maximum=1)
        for text, expected in (("/item 1", 1), ("/item 9", 9), ("/item 0", None), ("/item 10", None)):
            self.assertEqual(self.message(text).command_int_arg(minimum=1, maximum=9), expected)
        self.assertFalse(self.bot.mock_calls)

    async def test_route_handler_decides_what_to_do_with_parsed_value(self):
        app = bt.App(self.bot)
        seen = []

        @app.command("item")
        async def handler(message):
            seen.append((message.command_args, message.command_int_arg(minimum=1, maximum=100)))

        for index, text in enumerate(("/item  ۱۲  ", "/item 0", "/item 1 2", "/item +9", "/item@other 9"), 1):
            await app.dispatch({"update_id": index, "message": {
                "message_id": index, "chat": {"id": 5}, "text": text,
            }}, username="sample")
        self.assertEqual(seen, [("۱۲", 12), ("0", None), ("1 2", None), ("+9", 9)])
        self.assertFalse(self.bot.mock_calls)
