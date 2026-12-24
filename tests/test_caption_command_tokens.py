"""Deferred offline caption-only argument tokenizer compatibility fixtures."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class CaptionCommandTokensTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, caption, *, text=None):
        return bt.Message(7, bt.Chat(42), text, {"caption": caption}, self.bot)

    def test_caption_only_quoted_unicode_raw_tail_and_independent_text(self):
        for caption, expected in (
            ('/upload "گزارش فایل" ۱۲', ("گزارش فایل", "۱۲")),
            ("/upload 'فایل نمونه'\u2003فوری", ("فایل نمونه", "فوری")),
            ('/upload "" a"b c"d', ("", "ab cd")),
            ("/upload a\\ ", ("a ",)),
            ("/upload", ()),
            ("/upload@OtherBot arg", ("arg",)),
            ("/legacy/path arg", ("arg",)),
            ("/upload $HOME * #tag", ("$HOME", "*", "#tag")),
        ):
            with self.subTest(caption=caption):
                message = self.message(caption, text="/help text-only")
                result = message.caption_command_tokens()
                self.assertIsInstance(result, bt.CommandTokens)
                self.assertTrue(result.ok)
                self.assertEqual(result.tokens, expected)
                self.assertEqual(message.command_tokens().tokens, ("text-only",))
        tail = self.message("/upload a\\ ")
        self.assertEqual(tail.caption_command_args, "a\\")
        self.assertEqual(tail.caption_command_tokens().tokens, ("a ",))
        self.assertFalse(bt.filters.caption_command("upload", username="MyBot").matches(
            self.message("/upload@OtherBot arg")))
        self.assertEqual(self.bot.mock_calls, [])

    def test_neutral_failures_and_exact_existing_tokenizer_bounds(self):
        marker = "synthetic-private-caption"
        class TextSubclass(str):
            def split(self, *args, **kwargs):
                raise AssertionError("nonplain caption must not execute a custom split")

        for caption, reason in (
            (None, "not_command"), (7, "not_command"), ("plain", "not_command"),
            (" /upload arg", "not_command"), ("/", "not_command"),
            ("/upload@", "not_command"), ("/upload@bot/name", "not_command"),
            ("/upload@x@y", "not_command"), (TextSubclass("/upload arg"), "not_command"),
            ('/upload "' + marker, "malformed_quote"),
            ("/upload " + marker + "\\", "invalid_escape"),
            (r"/upload \q", "invalid_escape"),
            ("/upload " + marker + "\ud800", "invalid_unicode"),
            ("x" * 4097, "input_too_large"),
            ("/up " + "x" * 4093, "input_too_large"),
            ("/up " + "😀" * 4093, "input_too_large"),
            ("/up " + " ".join(['""'] * 33), "too_many_tokens"),
        ):
            with self.subTest(reason=reason):
                result = self.message(caption, text="/valid text").caption_command_tokens()
                self.assertFalse(result.ok)
                self.assertIsNone(result.tokens)
                self.assertEqual(result.reason, reason)
                self.assertNotIn(marker, repr(result))
        for argument in ("x" * 4092, "😀" * 4092):
            result = self.message("/up " + argument).caption_command_tokens()
            self.assertEqual(result.tokens, (argument,))
        self.assertEqual(self.message("/up " + " ".join(['""'] * 32)).caption_command_tokens().tokens, ('',)*32)
        private = self.message('/up "' + marker + '"').caption_command_tokens()
        self.assertEqual(private.tokens, (marker,))
        self.assertNotIn(marker, repr(private))
        self.assertEqual(self.bot.mock_calls, [])

    async def test_real_caption_route_and_ordinary_command_priority_unchanged(self):
        app = bt.App(self.bot)
        upload, ordinary, fallback = AsyncMock(), AsyncMock(), AsyncMock()
        app.on_message(bt.filters.caption_command("upload", username="MyBot") & bt.filters.document(require_typed=True))(upload)
        app.command("help")(ordinary)
        app.on_message(fallback)
        def event(caption, text=None):
            return {"update_id":17,"message":{"message_id":41,"chat":{"id":42},"text":text,"caption":caption,
                    "document":{"file_id":"SYNTHETIC_MEDIA","file_unique_id":"SYNTHETIC_UNIQUE"}}}
        await app.dispatch(event('/upload@MYBOT "گزارش فایل" ۱۲'))
        upload.assert_awaited_once()
        message = upload.await_args.args[0]
        self.assertEqual(message.caption_command_tokens().tokens, ("گزارش فایل", "۱۲"))
        self.assertFalse(message.command_tokens().ok)
        self.assertEqual(message.document.file_id, "SYNTHETIC_MEDIA")
        await app.dispatch(event('/upload "ignored caption"', text="/help text"))
        ordinary.assert_awaited_once()
        self.assertEqual(upload.await_count, 1)
        await app.dispatch(event('/upload@OtherBot "foreign"'))
        fallback.assert_awaited_once()
        self.assertEqual(upload.await_count, 1)
        self.assertEqual(self.bot.mock_calls, [])
