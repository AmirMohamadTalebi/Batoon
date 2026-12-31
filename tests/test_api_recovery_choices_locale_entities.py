"""Public API coverage for ordered menus, local rendering, and typed text spans."""

from collections import UserDict
from types import MappingProxyType
import asyncio
import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt
from batoon import models
from test_offline_network import block_external_network


class OfflinePublicAPI(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())


class CallbackChoicesTests(OfflinePublicAPI):
    def test_order_labels_payloads_and_explicit_group_decoder(self):
        choices = {"hours": "ساعت کاری", "contact": "تماس", "faq:top": "راهنما"}
        keyboard = bt.InlineKeyboard.from_callback_choices(choices, namespace="support", columns=2)
        wire = keyboard.to_dict()["inline_keyboard"]
        choices["hours"] = "ساعات"
        choices.clear()
        self.assertEqual(wire, [
            [{"text": "ساعت کاری", "callback_data": "support:hours"},
             {"text": "تماس", "callback_data": "support:contact"}],
            [{"text": "راهنما", "callback_data": "support:faq:top"}],
        ])
        bot = AsyncMock(spec=bt.Bot)
        self.assertEqual([
            bt.CallbackQuery.from_dict(bot, {"id": "click", "data": b["callback_data"]}).group_value("support")
            for row in wire for b in row
        ], ["hours", "contact", "faq:top"])
        self.assertFalse(bot.mock_calls)
        self.assertEqual(keyboard.to_dict()["inline_keyboard"], wire)

    def test_native_columns_namespace_and_utf8_boundaries(self):
        valid = "😀" * 15 + "ab"
        self.assertEqual(len(("n:" + valid).encode("utf-8")), 64)
        keyboard = bt.InlineKeyboard.from_callback_choices({valid: "سلام"}, namespace="n", columns=4)
        self.assertEqual(keyboard.to_dict()["inline_keyboard"][0][0]["callback_data"], "n:" + valid)
        for namespace, choices, columns, exception in (
            ("n", {}, 1, ValueError), ("n", {str(i): "x" for i in range(257)}, 1, ValueError),
            ("n", {1: "x"}, 1, TypeError), ("n", {"x": 1}, 1, TypeError),
            ("n", {"": "x"}, 1, ValueError), ("n", {valid + "x": "x"}, 1, ValueError),
            ("n", {"x": "\ud800"}, 1, ValueError), ("n", {"\ud800": "x"}, 1, ValueError),
            (" ", {"x": "x"}, 1, ValueError), ("n:", {"x": "x"}, 1, ValueError),
            ("n", {"x": "x"}, True, TypeError), ("n", {"x": "x"}, 0, ValueError),
            ("n", UserDict({"x": "x"}), 1, TypeError),
        ):
            with self.subTest(namespace=namespace, columns=columns, exception=exception):
                with self.assertRaises(exception):
                    bt.InlineKeyboard.from_callback_choices(choices, namespace=namespace, columns=columns)


class LocaleRenderTests(OfflinePublicAPI):
    def test_locale_fallback_is_per_key_and_values_are_literal(self):
        catalog = bt.LocaleCatalog({
            "en": {"hello": "Hello {name}!", "tip": "{{x}} {name}", "status": "Ready"},
            "fa": {"hello": "سلام {name}!"},
            "fa-IR": {"status": ""},
        }, default="en")
        self.assertEqual(catalog.render("hello", {"name": "امیر"}, language_code="FA-ir"), "سلام امیر!")
        self.assertEqual(catalog.render("tip", {"name": "{else}"}, language_code="fa-IR"), "{x} {else}")
        self.assertEqual(catalog.render("status", {}, language_code="fa-IR"), "")
        self.assertEqual(catalog.render("hello", {"name": "امیر"}, language_code="fa_IR"), "Hello امیر!")
        self.assertEqual(catalog.text("hello", language_code="fa-IR"), "سلام {name}!")

    def test_literal_grammar_and_size_are_fail_closed(self):
        for invalid in ("{}", "{0}", "{name.x}", "{x[y]}", "{name!r}", "{name:^10}", "{", "}", "{a-b}"):
            with self.subTest(invalid=invalid):
                catalog = bt.LocaleCatalog({"en": {"k": invalid}}, default="en")
                with self.assertRaisesRegex(ValueError, "invalid placeholder syntax"):
                    catalog.render("k", {"name": "x", "x": "y"})
        catalog = bt.LocaleCatalog({"en": {"k": "{name}{name}"}}, default="en")
        exact = "😀" * 2048
        self.assertEqual(catalog.render("k", {"name": exact}), exact * 2)
        with self.assertRaisesRegex(ValueError, "UTF-8 byte limit"):
            catalog.render("k", {"name": exact + "a"})
        with self.assertRaisesRegex(KeyError, "render value is missing"):
            catalog.render("k", {})
        with self.assertRaises(TypeError):
            catalog.render("k", MappingProxyType({"name": "a"}))
        with self.assertRaises(TypeError):
            catalog.render("k", {"name": object()})
        with self.assertRaises(ValueError):
            catalog.render("k", {"name": "\ud800"})


class TypedEntitySpansTests(OfflinePublicAPI):
    def test_utf16_exact_alignment_metadata_order_and_old_helpers(self):
        cases = ("telegram", "bale")
        raw = {
            "message_id": 10, "chat": {"id": 20}, "text": "😀 #ب #ب", "caption": "🌱 !",
            "entities": [
                {"type": "hashtag", "offset": 6, "length": 2},
                {"type": "bold", "offset": 1, "length": 1},
                {"type": "hashtag", "offset": 3, "length": 2},
                {"type": "text_link", "offset": 3, "length": 2, "url": "https://example.invalid"},
            ],
            "caption_entities": [{"type": "bold", "offset": 3, "length": 1}],
        }
        for platform in cases:
            with self.subTest(platform=platform):
                bot = bt.Bot("SYNTHETIC_ENTITY_TOKEN", platform=platform)
                self.addCleanup(lambda bot=bot: asyncio.run(bot.aclose()))
                message = bt.Message.from_dict(bot, raw)
                with patch("batoon.models._entity_source", wraps=models._entity_source) as read:
                    spans = message.entity_spans()
                    read.assert_called_once_with(raw["text"])
                self.assertEqual(tuple(text for _, text in spans), ("#ب", "#ب", "#ب"))
                self.assertEqual(tuple(entity.offset for entity, _ in spans), (6, 3, 3))
                self.assertEqual(message.entity_spans("hashtag"), spans[:2])
                self.assertEqual(message.entity_spans("Hashtag"), ())
                self.assertEqual(spans[-1][0].url, "https://example.invalid" if platform == "telegram" else None)
                self.assertEqual(message.entity_spans("bold", caption=True), ((bt.MessageEntity("bold", 3, 1), "!"),))
                self.assertEqual(message.entity_texts(), tuple(text for _, text in spans))
                self.assertEqual(message.entity_types(), ("hashtag", "text_link"))
                self.assertIs(message.raw, raw)
                with self.assertRaisesRegex(TypeError, "kind"):
                    message.entity_spans(True)
                with self.assertRaisesRegex(TypeError, "caption"):
                    message.entity_spans(caption=1)
