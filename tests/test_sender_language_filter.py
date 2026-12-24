"""Deferred offline acceptance fixtures for explicit sender-language hint filters."""

from functools import partial
import unittest
from unittest.mock import AsyncMock

import batoon as bt


def sender(code, user_id=7, **extra):
    return {"id": user_id, "language_code": code, **extra}


class SenderLanguageFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, code=None, *, chat_type="private", text="سلام", raw=None):
        data = {"from": sender(code)} if raw is None else raw
        return bt.Message(7, bt.Chat(42, chat_type), text, data, self.bot)

    def test_exact_default_and_opt_in_primary_compare_normalized_tags(self):
        f = bt.filters
        exact = f.sender_language("FA-ir")
        root_exact = f.sender_language("fa")
        primary = f.sender_language("Fa-IR", primary=True)
        for code in ("fa-IR", "FA-ir", "fA-Ir", "fa", "FA", "fa-AF", "fa-Latn", "fa-Arab-IR", "ar", "en"):
            with self.subTest(code=code):
                self.assertEqual(exact.matches(self.message(code)), code.lower() == "fa-ir")
                self.assertEqual(root_exact.matches(self.message(code)), code.lower() == "fa")
                self.assertEqual(primary.matches(self.message(code)), code.lower().split("-")[0] == "fa")
        self.assertTrue(f.sender_language("fa", primary=True).matches(self.message("fa-IR")))
        self.assertFalse(f.sender_language("fa", primary=False).matches(self.message("fa-IR")))
        self.assertTrue(f.sender_language("SR-cYRL-rs").matches(self.message("sr-Cyrl-RS")))
        self.assertFalse(f.sender_language("sr-Cyrl").matches(self.message("sr-Cyrl-RS")))
        self.assertTrue(f.sender_language("sr-Latn", primary=True).matches(self.message("sr-Cyrl-RS")))
        self.assertTrue(f.sender_language("abc-Latn-419").matches(self.message("ABC-latn-419")))
        self.assertTrue(f.sender_language("xx").matches(self.message("XX")))  # syntax, not language registry
        self.assertEqual(self.bot.mock_calls, [])

    def test_malformed_absent_and_nonplain_hints_false_even_with_primary(self):
        class TextSubclass(str):
            def lower(self):
                raise AssertionError("nonplain locale hint must not execute hooks")
        malformed = (
            None, "", " ", " fa", "fa ", "fa_IR", "fa--IR", "fa-IR-extra", "fa-ایران",
            "fa-Latn-1234", "fa-USA", "fa-private-foo", "synthetic-private-marker\ud800",
            "f", "fa" * 10000, 7, True, [], b"fa", {"code": "fa"}, TextSubclass("fa"),
            "fa-１２３", "fа",  # Cyrillic letter in otherwise Latin text
        )
        for index, code in enumerate(malformed):
            with self.subTest(case=index):
                self.assertFalse(bt.filters.sender_language("fa").matches(self.message(code)))
                self.assertFalse(bt.filters.sender_language("fa", primary=True).matches(self.message(code)))
        self.assertFalse(bt.filters.sender_language("fa", primary=True).matches(self.message(raw={"from": {"id": 7}})))
        self.assertFalse(bt.filters.sender_language("fa", primary=True).matches(self.message(raw={})))
        self.assertEqual(self.bot.mock_calls, [])

    def test_current_user_only_no_forward_chat_member_or_other_fallback(self):
        condition = bt.filters.sender_language("fa", primary=True)
        forwarded = {"forward_from": sender("fa-IR", 8)}
        # A current hint wins over other raw hints; a missing current user
        # never borrows another identity or chat language.
        self.assertTrue(condition.matches(self.message(raw={
            "from": sender("fa", 7), "forward_from": sender("en", 8),
        })))
        self.assertFalse(condition.matches(self.message(raw={"from": sender("en"), **forwarded})))
        for raw in (
            forwarded,
            {"forward_origin": {"type": "user", "sender_user": sender("fa-IR", 8)}},
            {"sender_chat": {"id": 42, "language_code": "fa-IR"}},
            {"chat": {"id": 42, "language_code": "fa-IR"}},
            {"new_chat_members": [sender("fa-IR", 8)]},
            {"left_chat_member": sender("fa-IR", 8)},
            {"reply_to_message": {"message_id": 1, "chat": {"id": 42}, "from": sender("fa-IR", 8)}},
            {"from": sender("fa-IR", True)},
            {"from": sender("fa-IR", "7")},
            {"from": {"language_code": "fa-IR"}},
            {"from": None, "language_code": "fa-IR"},
            {"from": {"id": 7, "first_name": "فارسی"}, "language_code": "fa-IR"},
        ):
            self.assertFalse(condition.matches(self.message(raw=raw)))
        for sender_chat in ({"id": 9}, {}, 0, False, "malformed"):
            raw = {"from": sender("fa-IR"), "sender_chat": sender_chat}
            sample = self.message(raw=raw)
            self.assertIsNone(sample.sender)
            self.assertFalse(condition.matches(sample))
        self.assertTrue(condition.matches(self.message(raw={"from": sender("fa"), "sender_chat": None})))
        # The hint is not an implicit sender-is-human or authorization filter.
        bot_sender = self.message(raw={"from": sender("fa", is_bot=True)})
        self.assertTrue(condition.matches(bot_sender))
        self.assertTrue(bt.filters.sender_is_bot(True).matches(bot_sender))
        self.assertFalse((condition & bt.filters.sender_is_bot(False)).matches(bot_sender))
        self.assertEqual(self.bot.mock_calls, [])

    def test_invalid_configuration_neutral_errors_and_catalog_fallback_is_separate(self):
        class TextSubclass(str):
            pass
        for tag in (None, True, 7, [], TextSubclass("fa")):
            with self.assertRaises(TypeError) as caught:
                bt.filters.sender_language(tag)
            self.assertNotIn("synthetic-private-marker", str(caught.exception))
        for tag in ("", " ", " fa", "fa_IR", "fa--IR", "fa-IR-extra", "f", "fa-ایران",
                    "synthetic-private-marker\ud800", "fa" * 10000):
            with self.assertRaises(ValueError) as caught:
                bt.filters.sender_language(tag)
            self.assertNotIn("synthetic-private-marker", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
        for primary in (None, 0, 1, "true", [], "synthetic-private-marker"):
            with self.assertRaises(TypeError) as caught:
                bt.filters.sender_language("fa", primary=primary)
            self.assertNotIn("synthetic-private-marker", str(caught.exception))

        catalog = bt.LocaleCatalog({"fa": {"hello": "سلام"}, "en": {"hello": "Hello"}}, default="fa")
        sample = self.message("fa-IR")
        self.assertEqual(catalog.text("hello", language_code=sample.sender.language_code), "سلام")
        self.assertFalse(bt.filters.sender_language("fa").matches(sample))
        self.assertTrue(bt.filters.sender_language("fa", primary=True).matches(sample))
        missing = self.message(raw={})
        self.assertEqual(catalog.text("hello", language_code=None), "سلام")
        self.assertFalse(bt.filters.sender_language("fa", primary=True).matches(missing))

    async def test_real_router_priority_and_explicit_private_composition(self):
        f = bt.filters
        app = bt.App(self.bot)
        exact, primary, command, existing, fallback = (AsyncMock() for _ in range(5))
        app.command("start")(command)
        app.on_message(f.text("old"))(existing)
        language_routes = bt.Router()
        language_routes.on_message(f.sender_language("fa-IR") & f.private)(exact)
        language_routes.on_message(f.sender_language("fa", primary=True) & f.private)(primary)
        app.include_router(language_routes)
        app.on_message(fallback)
        for index, (code, chat_type, text) in enumerate((
            ("FA-ir", "private", "hello"),
            ("fa-AF", "private", "hello"),
            ("fa", "group", "hello"),
            (None, "private", "hello"),
            ("fa-IR", "private", "/start"),
            ("fa-IR", "private", "old"),
            ("fa_IR", "private", "hello"),
        ), 1):
            message = self.message(code, chat_type=chat_type, text=text)
            before = dict(message.raw["from"])
            await app.dispatch(bt.Update(index, message, {}))
            self.assertEqual(message.raw["from"], before)
        exact.assert_awaited_once()
        primary.assert_awaited_once()
        command.assert_awaited_once()
        existing.assert_awaited_once()
        self.assertEqual(fallback.await_count, 3)
        self.assertEqual(self.bot.mock_calls, [])

    async def test_uncalled_and_partial_factory_rejected_without_replacing_fallback(self):
        app = bt.App(self.bot)
        normal, edited = AsyncMock(), AsyncMock()
        app.on_message(normal)
        app.on_edited_message(edited)
        before = app.describe_routes()
        for factory in (bt.filters.sender_language, partial(bt.filters.sender_language, "fa", primary=True)):
            for register in (app.on_message, app.on_edited_message,
                             app.on_message(bt.filters.text), app.command("help")):
                with self.assertRaisesRegex(TypeError, "Call it first"):
                    register(factory)
        self.assertEqual(app.describe_routes(), before)
        await app.dispatch(bt.Update(1, self.message("fa"), {}))
        await app.dispatch(bt.Update(2, None, {}, edited_message=self.message("en")))
        normal.assert_awaited_once()
        edited.assert_awaited_once()
        self.assertEqual(self.bot.mock_calls, [])
