"""Deferred offline acceptance fixtures for opt-in Persian whole-text matching."""

from functools import partial
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class PersianTextFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, text=None, *, caption=None, chat_type="private"):
        raw = {} if caption is None else {"caption": caption}
        return bt.Message(7, bt.Chat(42, chat_type), text, raw, self.bot)

    def test_only_arabic_yeh_and_kaf_match_persian_equivalents_both_directions(self):
        f = bt.filters
        variants = ("کتاب خوبی", "كتاب خوبي", "كتاب خوبی", "کتاب خوبي")
        for configured in variants:
            condition = f.persian_text(configured)
            self.assertIsInstance(condition, f.MessageFilter)
            for received in variants:
                with self.subTest(configured=configured, received=received):
                    message = self.message(received)
                    self.assertTrue(condition.matches(message))
                    self.assertEqual(message.text, received)
        self.assertTrue(f.persian_text("ی").matches(self.message("ي")))
        self.assertTrue(f.persian_text("ك").matches(self.message("ک")))
        self.assertTrue(f.persian_text("").matches(self.message("")))

    def test_not_a_general_unicode_normalization_search_trimming_or_casefold(self):
        # These distinctions matter in both directions. No Arabic/Persian
        # digit conversion, NFC/NFKC, punctuation or spacing cleanup occurs.
        distinct = (
            ("ه", "ة"), ("ی", "ى"), ("ک", "گ"), ("ا", "أ"),
            ("علی", "علیِ"), ("علی", "علي\u0651"),
            ("کتاب", "کِتاب"),
            ("می‌روم", "میروم"), ("می‌روم", "مي\u200dروم"),
            ("کتاب", "کتاب\u200b"), ("کتاب", "کتاب\u200f"),
            ("کتاب", " کتاب"), ("کتاب", "کتاب "), ("کتاب", "کتاب\n"),
            ("الف ب", "الف\u00a0ب"), ("الف ب", "الف  ب"),
            ("کتاب", "کتاب خوب"), ("کتاب", "این كتاب"),
            ("کد۱۲", "كد12"), ("کد۱۲", "كد١٢"),
            ("کد, کد", "كد، كد"), ("کد?", "كد؟"),
            ("Hello کتاب", "hello كتاب"), ("Café", "Cafe\u0301"), ("A", "Ａ"),
        )
        for first, second in distinct:
            with self.subTest(first=first, second=second):
                self.assertFalse(bt.filters.persian_text(first).matches(self.message(second)))
                self.assertFalse(bt.filters.persian_text(second).matches(self.message(first)))
        # A retained mark/space/case may match when actually equal on both sides.
        self.assertTrue(bt.filters.persian_text(" Hello می‌رومِ ").matches(self.message(" Hello مي‌رومِ ")))

    def test_text_source_only_and_old_text_caption_defaults_remain_exact(self):
        f = bt.filters
        label = "کد"
        arabic = self.message("كد", caption="کد")
        self.assertTrue(f.persian_text(label).matches(arabic))
        self.assertFalse(f.text(label).matches(arabic))
        self.assertTrue(f.caption(label).matches(arabic))
        self.assertTrue(f.text_or_caption(label).matches(arabic))
        caption_only = self.message(None, caption="کد")
        self.assertFalse(f.persian_text(label).matches(caption_only))
        self.assertTrue(f.caption(label).matches(caption_only))
        self.assertTrue(f.text_or_caption(label).matches(caption_only))
        arabic_caption_only = self.message(None, caption="كد")
        self.assertFalse(f.caption(label).matches(arabic_caption_only))
        self.assertFalse(f.text_or_caption(label).matches(arabic_caption_only))
        self.assertFalse(f.persian_text(label).matches(self.message("wrong", caption="کد")))
        self.assertFalse(f.persian_text("").matches(self.message(None, caption="")))
        self.assertTrue(f.text("Hello", ignore_case=True).matches(self.message("hello")))
        self.assertFalse(f.persian_text("Hello").matches(self.message("hello")))
        self.assertEqual(arabic.text, "كد")
        self.assertEqual(arabic.caption, "کد")
        self.assertEqual(arabic.raw, {"caption": "کد"})

    def test_invalid_configuration_neutral_errors_and_provider_input_safe_false(self):
        class TextSubclass(str):
            def encode(self, *args, **kwargs):
                raise AssertionError("nonplain string must not execute hooks")
            def translate(self, *args, **kwargs):
                raise AssertionError("nonplain string must not execute hooks")

        bad_type = (None, True, 9, b"abc", TextSubclass("کد"), ["کد"])
        for index, value in enumerate(bad_type):
            with self.subTest(index=index), self.assertRaises(TypeError) as caught:
                bt.filters.persian_text(value)
            self.assertNotIn("synthetic-private-marker", str(caught.exception))
        for value in ("synthetic-private-marker\ud800", "x" * 4097, "😀" * 4097):
            with self.assertRaises(ValueError) as caught:
                bt.filters.persian_text(value)
            self.assertNotIn("synthetic-private-marker", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
        condition = bt.filters.persian_text("کد")
        for value in (*bad_type, "synthetic-private-marker\ud800", "x" * 4097):
            self.assertFalse(condition.matches(self.message(value)))
        self.assertFalse(bt.filters.persian_text("ک" * 4096).matches(self.message("ك" * 4097)))
        self.assertTrue(bt.filters.persian_text("ک" * 4096).matches(self.message("ك" * 4096)))
        self.assertTrue(bt.filters.persian_text("😀" * 4096).matches(self.message("😀" * 4096)))

    async def test_real_router_composition_matches_opt_in_and_does_not_change_command_identity(self):
        f = bt.filters
        app = bt.App(self.bot)
        exact, localized, command, fallback = (AsyncMock() for _ in range(4))
        app.command("کد")(command)
        app.on_message(f.text("کد"))(exact)
        menu = bt.Router()
        menu.on_message(f.private & f.persian_text("کد"))(localized)
        app.include_router(menu)
        app.on_message(fallback)

        for index, (text, chat_type) in enumerate((
            ("کد", "private"), ("كد", "private"), ("كد", "group"),
            ("كِد", "private"), ("/کد", "private"), ("/كد", "private"),
        ), 1):
            message = self.message(text, chat_type=chat_type)
            await app.dispatch(bt.Update(index, message, {}))
            self.assertEqual(message.text, text)
        exact.assert_awaited_once()
        localized.assert_awaited_once()
        command.assert_awaited_once()
        self.assertEqual([call.args[0].text for call in fallback.await_args_list],
                         ["كد", "كِد", "/كد"])
        self.assertEqual(self.bot.mock_calls, [])

    async def test_uncalled_factory_and_partial_do_not_replace_existing_fallback(self):
        app = bt.App(self.bot)
        normal, edited = AsyncMock(), AsyncMock()
        app.on_message(normal)
        app.on_edited_message(edited)
        before = app.describe_routes()
        for factory in (bt.filters.persian_text, partial(bt.filters.persian_text, "کد")):
            for registration in (
                app.on_message, app.on_edited_message,
                app.on_message(bt.filters.text), app.command("help"),
            ):
                with self.assertRaisesRegex(TypeError, "Call it first"):
                    registration(factory)
        self.assertEqual(app.describe_routes(), before)
        await app.dispatch(bt.Update(1, self.message("text"), {}))
        await app.dispatch(bt.Update(2, None, {}, edited_message=self.message("edit")))
        normal.assert_awaited_once()
        edited.assert_awaited_once()
        self.assertEqual(self.bot.mock_calls, [])
