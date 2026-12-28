"""Offline inspection of same-scope reported Telegram quote metadata."""
import unittest
from dataclasses import replace

import httpx
import batoon as bt


class TelegramReceivedReplyQuoteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def reject(_request):
            self.fail("quote inspection must not send requests")

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(reject), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)

    def original(self, **extra):
        return {"message_id": 7, "date": 12, "chat": {"id": 42, "type": "supergroup"}, **extra}

    def message(self, quote, original=None, bot=None, **extra):
        return bt.Message.from_dict(bot or self.telegram, {
            "message_id": 8, "date": 13, "chat": {"id": 42, "type": "supergroup"},
            "quote": quote, "reply_to_message": original, **extra,
        })

    async def test_reported_exact_selection_and_repr_privacy(self):
        secret = "اطلاعات خصوصی"
        raw_quote = {"text": secret, "position": 3, "is_manual": True}
        message = self.message(raw_quote, self.original(text="📦 " + secret))
        info = message.reply_quote_info
        self.assertIsInstance(info, bt.ReplyQuoteInfo)
        self.assertEqual((info.text, info.position_utf16, info.is_manual,
                          info.original_message_id, info.matches_reported_original),
                         (secret, 3, True, 7, True))
        self.assertNotIn(secret, repr(info))
        self.assertNotIn(secret, repr(message))
        self.assertIs(message.raw["quote"], raw_quote)
        raw_quote["text"] = "modified"
        self.assertEqual(info.text, secret)

    async def test_approximate_position_and_caption_match_are_distinct(self):
        quote = {"text": "سفارش", "position": 0}
        original = self.original(caption="📦 سفارش")
        info = self.message(quote, original).reply_quote_info
        self.assertFalse(info.is_manual)
        self.assertFalse(info.matches_reported_original)
        quote["position"] = 3
        self.assertTrue(self.message(quote, original).reply_quote_info.matches_reported_original)
        self.assertIsNone(self.message(quote, self.original()).reply_quote_info.matches_reported_original)
        self.assertIsNone(self.message(quote, self.original(text="\ud800")).reply_quote_info.matches_reported_original)

    async def test_valid_formatting_remains_raw_and_invalid_boundaries_reject(self):
        quote = {"text": "📦", "position": 0, "entities": [
            {"type": "custom_emoji", "offset": 0, "length": 2, "custom_emoji_id": "private-marker"},
        ]}
        info = self.message(quote, self.original(text="📦")).reply_quote_info
        self.assertEqual(info.text, "📦")
        self.assertNotIn("private-marker", repr(info))
        for entity in (
            {"type": "bold", "offset": 1, "length": 1},
            {"type": "bold", "offset": 0, "length": 1},
            {"type": "bold", "offset": 0, "length": True},
            {"type": "bold", "offset": 0, "length": 3},
            None,
        ):
            with self.subTest(entity=entity):
                self.assertIsNone(self.message({**quote, "entities": [entity]}, self.original(text="📦")).reply_quote_info)

    async def test_missing_external_or_special_scope_rejected(self):
        quote = {"text": "value", "position": 0}
        ordinary = self.original(text="value")
        cases = [
            self.message(quote), self.message(quote, ordinary, bot=self.bale),
            self.message(quote, self.original(date=0)), self.message(quote, self.original(message_id=True)),
            self.message(quote, self.original(chat={"id": 99, "type": "supergroup"})),
            self.message(quote, self.original(chat={"id": 42, "type": "private"}, text="value")),
            self.message(quote, self.original(text="value", caption="value")),
            self.message(quote, self.original(text="value", rich_message={})),
            self.message(quote, self.original(caption="value", rich_texts=[])),
            self.message(quote, self.original(message_thread_id=8)),
            self.message(quote, ordinary, message_thread_id=8),
            self.message(quote, ordinary, external_reply=None),
            self.message(quote, ordinary, business_connection_id="private"),
            self.message(quote, self.original(business_connection_id="private")),
            self.message(quote, ordinary, ephemeral_message_id=7),
            replace(self.message(quote, ordinary), message_id=9),
        ]
        for message in cases:
            self.assertIsNone(message.reply_quote_info)
        same_topic = self.message(quote, self.original(text="value", message_thread_id=8),
                                  message_thread_id=8)
        self.assertEqual(same_topic.reply_quote_info.original_message_id, 7)

    async def test_entity_kind_and_explicit_date_validation(self):
        original = self.original(text="value")
        base = {"text": "value", "position": 0}
        for kind in ("", " ", chr(0xd800)):
            quote = {**base, "entities": [{"type": kind, "offset": 0, "length": 1}]}
            self.assertIsNone(self.message(quote, original).reply_quote_info)
            self.assertFalse(bt.filters.reply_quote().matches(self.message(quote, original)))
        for date in (False, 0, -1, "1", 1.0, None, 2**63):
            self.assertIsNone(self.message(base, original, date=date).reply_quote_info)
            self.assertIsNone(self.message(base, self.original(text="value", date=date)).reply_quote_info)
        future = {**base, "entities": [{"type": "future_kind", "offset": 0, "length": 1}]}
        self.assertEqual(self.message(future, original).reply_quote_info.text, "value")
        partial = self.message(base, original)
        del partial.raw["date"]
        self.assertEqual(partial.reply_quote_info.text, "value")

    async def test_malformed_quote_shape_and_bounds_are_not_typed(self):
        base = {"text": "value", "position": 0}
        cases = [None, [], {}, {"text": 1, "position": 0}, {"text": "", "position": 0},
                 {"text": "\ud800", "position": 0}, {"text": "x" * 1025, "position": 0},
                 {**base, "position": -1}, {**base, "position": 8193},
                 {**base, "position": True}, {**base, "position": 1.0},
                 {**base, "is_manual": False}, {**base, "is_manual": None},
                 {**base, "rich_texts": []}, {**base, "entities": {}},
                 {**base, "entities": [None] * 257}]
        for quote in cases:
            with self.subTest(type=type(quote)):
                self.assertIsNone(self.message(quote, self.original(text="value")).reply_quote_info)
