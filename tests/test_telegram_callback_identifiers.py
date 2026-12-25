"""Deferred, mock-only checks of Telegram callback identifiers."""
import unittest

import httpx
import batoon as bt


class TelegramCallbackIdentifiersTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("callback identifier inspection must not send requests")
        ), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)

    def callback(self, bot, **extra):
        raw = {"id": "synthetic", "data": "menu", "from": {"id": 71, "first_name": "Fixture", "is_bot": False}, **extra}
        return bt.CallbackQuery("synthetic", "menu", raw, bot)

    async def test_reported_inline_identity_is_not_an_attached_message_or_chat(self):
        callback = self.callback(self.telegram, inline_message_id="SYNTHETIC_INLINE",
                                 chat_instance="SYNTHETIC_CHAT")
        self.assertEqual(callback.inline_message_id, "SYNTHETIC_INLINE")
        self.assertEqual(callback.chat_instance, "SYNTHETIC_CHAT")
        self.assertIsNone(callback.message)
        self.assertIsNone(callback.message_id)
        self.assertIsNone(callback.chat_id)
        self.assertEqual(callback.sender_id, 71)
        self.assertFalse(callback.is_for_message(7, chat_id=42))
        self.assertNotIn("SYNTHETIC_INLINE", repr(callback))
        self.assertNotIn("SYNTHETIC_CHAT", repr(callback))
        self.assertEqual(callback.raw["inline_message_id"], "SYNTHETIC_INLINE")
        with self.assertRaises(ValueError):
            await callback.edit_text("Synthetic")
        ordinary = self.callback(self.telegram, chat_instance="OPAQUE", message={
            "message_id": 7, "date": 1, "chat": {"id": 42, "type": "private"},
        })
        self.assertEqual(ordinary.chat_id, 42)
        self.assertEqual(ordinary.chat_instance, "OPAQUE")
        self.assertIsNone(ordinary.inline_message_id)

    async def test_missing_and_malformed_identifiers_remain_unknown(self):
        class HostileString(str):
            def strip(self):
                raise AssertionError("custom string called")

        for name in ("inline_message_id", "chat_instance"):
            for value in (None, "", " \t", "\ud800", True, 42, [], {}, HostileString("x")):
                callback = self.callback(self.telegram, **{name: value})
                self.assertIsNone(getattr(callback, name))
                self.assertIs(callback.raw[name], value)
            self.assertIsNone(getattr(self.callback(self.telegram), name))
        # Preserve opaque identifier text exactly rather than trimming or parsing it.
        callback = self.callback(self.telegram, inline_message_id="  A-_=  ", chat_instance="001")
        self.assertEqual(callback.inline_message_id, "  A-_=  ")
        self.assertEqual(callback.chat_instance, "001")

    async def test_bale_ignores_telegram_identifiers_and_hostile_keys_are_not_read(self):
        callback = self.callback(self.bale, inline_message_id="INLINE", chat_instance="CHAT")
        self.assertIsNone(callback.inline_message_id)
        self.assertIsNone(callback.chat_instance)

        class HostileKey:
            def __hash__(self):
                return hash("inline_message_id")

            def __eq__(self, other):
                raise AssertionError("custom key compared")

        class HostileDict(dict):
            def get(self, *args):
                raise AssertionError("custom mapping read")

        for raw in ({HostileKey(): "INLINE"}, HostileDict(chat_instance="CHAT")):
            callback = bt.CallbackQuery("synthetic", None, raw, self.telegram)
            self.assertIsNone(callback.inline_message_id)
            self.assertIsNone(callback.chat_instance)
