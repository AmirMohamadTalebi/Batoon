"""Offline compose/route fixtures for exact reported Telegram quote filters."""
import unittest
from unittest.mock import AsyncMock

import httpx
import batoon as bt


class TelegramReplyQuoteFilterTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda _request: self.fail("quote filter must not perform requests")
        ), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)

    def event(self, quote=None, *, source="📦 ارسال سفارش", manual=True, position=3,
              original_chat=42, update_id=1, **extra):
        original = {"message_id": 7, "date": 12, "chat": {"id": original_chat, "type": "supergroup"}}
        if source is not None:
            original["text"] = source
        raw = {
            "message_id": 8, "date": 13, "chat": {"id": 42, "type": "supergroup"},
            "text": "آره", "reply_to_message": original, **extra,
        }
        if quote is not None:
            raw["quote"] = {"text": quote, "position": position}
            if manual:
                raw["quote"]["is_manual"] = True
        return {"update_id": update_id, "message": raw}

    def matches(self, condition, event, bot=None):
        return condition.matches(bt.Message.from_dict(bot or self.telegram, event["message"]))

    def test_exact_quote_manual_and_match_options(self):
        f = bt.filters.reply_quote("ارسال", manual_only=True, require_original_match=True)
        self.assertTrue(self.matches(f, self.event("ارسال")))
        self.assertFalse(self.matches(f, self.event("ارسال", manual=False)))
        self.assertFalse(self.matches(f, self.event("ارسال", position=0)))
        self.assertFalse(self.matches(f, self.event("ارسال", source=None)))
        self.assertFalse(self.matches(f, self.event("ارسال ")))
        self.assertFalse(self.matches(f, self.event("سفارش")))
        self.assertFalse(self.matches(f, self.event(None)))
        self.assertTrue(self.matches(bt.filters.reply_quote(), self.event("سفارش", position=2)))
        self.assertTrue(self.matches(bt.filters.reply_quote(manual_only=True), self.event("ارسال", source=None)))

    def test_scope_and_provider_and_subclass_fail_closed(self):
        f = bt.filters.reply_quote()
        self.assertFalse(self.matches(f, self.event("ارسال"), self.bale))
        self.assertFalse(self.matches(f, self.event("ارسال", original_chat=99)))
        self.assertFalse(self.matches(f, self.event("ارسال", business_connection_id="private")))
        self.assertFalse(self.matches(f, self.event("ارسال", external_reply={})))
        class Pretend(bt.Message):
            @property
            def reply_quote_info(self):
                raise AssertionError("custom quote accessor invoked")
        message = Pretend(8, bt.Chat(42), None, {}, self.telegram)
        self.assertFalse(f.matches(message))

    def test_contradictory_attached_type_and_rich_or_mixed_source_fail_closed(self):
        for condition in (bt.filters.reply_quote(), bt.filters.reply_quote("ارسال"),
                          bt.filters.reply_quote("ارسال", require_original_match=True)):
            for change in ({"chat": {"id": 42, "type": "private"}}, {"caption": "ارسال"},
                           {"rich_message": {}}, {"rich_texts": []}):
                event = self.event("ارسال")
                event["message"]["reply_to_message"].update(change)
                self.assertFalse(self.matches(condition, event))
        missing_source = self.event("ارسال", source=None)
        self.assertTrue(self.matches(bt.filters.reply_quote(), missing_source))
        self.assertFalse(self.matches(bt.filters.reply_quote(require_original_match=True), missing_source))

    def test_invalid_factory_options_and_registration_guard(self):
        for value in (True, 1, [], "", "\ud800", "x" * 1025):
            with self.assertRaises((ValueError, TypeError)):
                bt.filters.reply_quote(value)
        for params in ({"manual_only": 1}, {"manual_only": None}, {"require_original_match": "true"}):
            with self.assertRaises(TypeError):
                bt.filters.reply_quote(**params)
        app = bt.App(self.telegram)
        with self.assertRaisesRegex(TypeError, "uncalled filter factory"):
            app.on_message(bt.filters.reply_quote)
        with self.assertRaisesRegex(TypeError, "does not accept message filters"):
            app.on_callback(bt.filters.reply_quote)

    async def test_real_router_uses_quoted_selection_not_whole_message(self):
        app = bt.App(self.telegram)
        selected, fallback = AsyncMock(), AsyncMock()
        condition = bt.filters.reply_quote("ارسال", manual_only=True, require_original_match=True)
        app.on_message(condition & bt.filters.text("آره"))(selected)
        app.on_message(fallback)
        for i, quote in enumerate(("ارسال", "سفارش", None)):
            await app.dispatch(self.event(quote, update_id=i+1))
        await app.dispatch(self.event("ارسال", update_id=4, manual=False))
        self.assertEqual(selected.await_count, 1)
        self.assertEqual(fallback.await_count, 3)
