"""Deferred offline fixtures for typed Telegram text reply compatibility."""
import json
import unittest

import httpx

import batoon as bt


class TelegramTextReplyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []

        def fake_api(request):
            self.assertEqual(request.method, "POST")
            self.assertTrue(request.url.path.endswith("/sendMessage"))
            body = json.loads(request.content)
            self.posts.append((request.url.host, body))
            result = {"message_id": 25, "chat": {"id": 42, "type": "private"}, "text": body["text"]}
            if "message_thread_id" in body:
                result["message_thread_id"] = body["message_thread_id"]
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=self.http, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)

    async def test_native_typed_reply_and_handle_preserve_chat_topic(self):
        inbound = bt.Message.from_dict(self.telegram, {
            "message_id": 12, "chat": {"id": 42, "type": "private"}, "message_thread_id": 13,
        })
        sent = await inbound.reply("نمونه", allow_sending_without_reply=False)
        self.assertEqual((sent.message_id, sent.chat.id), (25, 42))
        handle = bt.MessageHandle(self.telegram, chat_id=42, message_id=12, thread_id=13)
        await handle.reply_text("نمونه")
        await inbound.reply("بدون نقل", reply_to_message_id=None)
        await inbound.answer("پاسخ ساده")
        common = {"chat_id": 42, "message_thread_id": 13}
        self.assertEqual(self.posts, [
            ("api.telegram.org", {**common, "text": "نمونه",
                                  "reply_parameters": {"message_id": 12, "allow_sending_without_reply": False}}),
            ("api.telegram.org", {**common, "text": "نمونه", "reply_parameters": {"message_id": 12}}),
            ("api.telegram.org", {**common, "text": "بدون نقل"}),
            ("api.telegram.org", {**common, "text": "پاسخ ساده"}),
        ])

    async def test_bale_legacy_and_raw_telegram_send_are_not_translated(self):
        await self.bale.send_text(42, "x", reply_to_message_id=12, allow_sending_without_reply=True)
        await self.bale.send_text(42, "x", reply_to_message_id=None)
        await self.telegram.call("sendMessage", chat_id=42, text="x", reply_to_message_id=12)
        await self.telegram.send_text(42, "x", reply_parameters={"message_id": 13})
        self.assertEqual(self.posts, [
            ("tapi.bale.ai", {"chat_id": 42, "text": "x", "reply_to_message_id": 12,
                             "allow_sending_without_reply": True}),
            ("tapi.bale.ai", {"chat_id": 42, "text": "x", "reply_to_message_id": None}),
            ("api.telegram.org", {"chat_id": 42, "text": "x", "reply_to_message_id": 12}),
            ("api.telegram.org", {"chat_id": 42, "text": "x", "reply_parameters": {"message_id": 13}}),
        ])

    async def test_conflicts_and_invalid_legacy_values_fail_without_request(self):
        inputs = (
            ({"reply_to_message_id": 12, "reply_parameters": {"message_id": 13}}, TypeError),
            ({"reply_to_message_id": None, "reply_parameters": {"message_id": 13}}, TypeError),
            ({"allow_sending_without_reply": True, "reply_parameters": {"message_id": 13}}, TypeError),
            ({"reply_to_message_id": True}, TypeError),
            ({"reply_to_message_id": "12"}, TypeError),
            ({"reply_to_message_id": 12, "allow_sending_without_reply": 1}, TypeError),
            ({"reply_to_message_id": 12, "allow_sending_without_reply": None}, TypeError),
            ({"allow_sending_without_reply": False}, ValueError),
            ({"reply_to_message_id": None, "allow_sending_without_reply": True}, ValueError),
        )
        for params, error in inputs:
            with self.subTest(params=params), self.assertRaises(error):
                await self.telegram.send_text(42, "x", **params)
        self.assertEqual(self.posts, [])
