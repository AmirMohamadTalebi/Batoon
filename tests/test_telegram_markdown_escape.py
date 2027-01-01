"""Pure ordinary Telegram MarkdownV2 literal fragment escaping."""
import json
import unittest

import httpx

import batoon as bt
from test_offline_network import block_external_network


class TelegramMarkdownEscapeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())

    def test_exact_documented_ascii_characters(self):
        # Directly enumerate the official punctuation, independently of the
        # implementation table and its construction.
        escaped_codes = {33, 35, 40, 41, 42, 43, 45, 46, 61, 62,
                         91, 92, 93, 95, 96, 123, 124, 125, 126}
        text = "".join(map(chr, range(128)))
        expected = "".join(("\\" + char) if ord(char) in escaped_codes else char
                           for char in text)
        self.assertEqual(bt.escape_telegram_markdown_v2(text), expected)
        for char in text:
            with self.subTest(code=ord(char)):
                self.assertEqual(bt.escape_telegram_markdown_v2(char),
                                 ("\\" + char) if ord(char) in escaped_codes else char)

    def test_preserve_literal_unicode_boundaries_and_whitespace(self):
        plain = "  فروشگاه A+B (جدید) 😀\u200d💻\nساعت ۱۲:۳۰!\t"
        expected = "  فروشگاه A\\+B \\(جدید\\) 😀\u200d💻\nساعت ۱۲:۳۰\\!\t"
        self.assertEqual(bt.escape_telegram_markdown_v2(plain), expected)
        for value in ("", "  \r\n\t", "سلام", "e\u0301", "\ufeff", "\U0010ffff"):
            self.assertEqual(bt.escape_telegram_markdown_v2(value), value)

    def test_backslash_is_literal_not_existing_markup_or_idempotent(self):
        self.assertEqual(bt.escape_telegram_markdown_v2(r"a\_b"), "a" + "\\" * 3 + "_b")
        once = bt.escape_telegram_markdown_v2("*")
        self.assertEqual(once, r"\*")
        self.assertEqual(bt.escape_telegram_markdown_v2(once), "\\" * 3 + "*")
        # The helper escapes only the supplied literal fragment, not any
        # intentionally formatted surrounding text.
        fragment = bt.escape_telegram_markdown_v2("A+B (new)")
        self.assertEqual(f"*Name:* {fragment}", r"*Name:* A\+B \(new\)")

    def test_validation_and_exact_local_input_capacity(self):
        class Custom(str):
            pass
        for value in (None, True, 1, b"text", Custom("text")):
            with self.assertRaises(TypeError):
                bt.escape_telegram_markdown_v2(value)
        for value in ("x" * 65537, "x\ud800", "\udfff", "😀" * 65537):
            with self.assertRaises(ValueError) as caught:
                bt.escape_telegram_markdown_v2(value)
            self.assertNotIn("x\ud800", str(caught.exception))
        self.assertEqual(bt.escape_telegram_markdown_v2("😀" * 65536), "😀" * 65536)
        self.assertEqual(bt.escape_telegram_markdown_v2("*" * 65536), r"\*" * 65536)

    async def test_explicit_existing_send_text_formatting_wire_is_unchanged(self):
        calls = []

        def serve(request):
            body = json.loads(request.content)
            calls.append((request.url.host, request.url.path.rsplit("/", 1)[-1], body))
            return httpx.Response(200, json={"ok": True, "result": {
                "chat": {"id": 42, "type": "private"}, "message_id": 9,
                "text": "Name: A+B (new)",
            }})

        async with httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False) as http:
            bot = bt.Bot("SYNTHETIC", platform="telegram", http_client=http)
            fragment = bt.escape_telegram_markdown_v2("A+B (new)")
            self.assertEqual(calls, [])
            # Offline mock only: composing a literal fragment does not send,
            # and the existing operation still uses the caller's parse_mode.
            await bot.send_text(42, f"*Name:* {fragment}", parse_mode="MarkdownV2")
        self.assertEqual(calls, [("api.telegram.org", "sendMessage", {
            "chat_id": 42, "text": r"*Name:* A\+B \(new\)", "parse_mode": "MarkdownV2",
        })])
