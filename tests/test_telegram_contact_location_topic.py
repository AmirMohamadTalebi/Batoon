"""Deferred offline regressions for Telegram topic-bound contacts and locations."""
import json
import unittest
from unittest.mock import AsyncMock

import batoon as bt
import httpx
from test_offline_network import block_external_network


class TelegramContactLocationTopicTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.posts = []
        self.override = {}

        def fake_api(request):
            method = request.url.path.rsplit("/", 1)[-1]
            body = json.loads(request.content)
            self.posts.append((request.url.host, method, body))
            result = {"message_id": 25, "chat": {"id": 42, "type": "private"}}
            if "message_thread_id" in body:
                result["message_thread_id"] = body["message_thread_id"]
            result.update(self.override)
            return httpx.Response(200, json={"ok": True, "result": result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=http)

    @staticmethod
    def message(bot, **fields):
        return bt.Message.from_dict(bot, {"message_id": 12, "chat": {"id": 42, "type": "private"}, **fields})

    @staticmethod
    def bound_operations(message):
        return ((message.answer_contact, ("000", "Fixture")), (message.reply_contact, ("000", "Fixture")),
                (message.answer_location, (0, 0)), (message.reply_location, (0, 0)))

    async def test_native_explicit_and_inherited_topic_preserve_quotes_and_live_fields(self):
        await self.telegram.send_contact(42, "000", "Fixture", message_thread_id=9)
        await self.telegram.send_location(42, 0, 0, message_thread_id=9, live_period=60, heading=1)
        message = self.message(self.telegram, is_topic_message=True, message_thread_id=7)
        for method, args in self.bound_operations(message):
            await method(*args)
            body = self.posts[-1][2]
            self.assertEqual(body["message_thread_id"], 7)
            if method.__name__.startswith("reply"):
                self.assertEqual(body["reply_parameters"], {"message_id": 12})
            else:
                self.assertNotIn("reply_parameters", body)
        await message.reply_location(0, 0, live_period=60, heading=1)
        self.assertEqual(self.posts[-1][2], {"chat_id": 42, "latitude": 0, "longitude": 0,
                                            "live_period": 60, "heading": 1, "message_thread_id": 7,
                                            "reply_parameters": {"message_id": 12}})
        self.assertEqual(self.posts[0][2], {"chat_id": 42, "phone_number": "000", "first_name": "Fixture",
                                           "message_thread_id": 9})
        self.assertEqual(self.posts[1][2]["message_thread_id"], 9)

    async def test_invalid_or_unsupported_topics_never_send_to_general_chat(self):
        for bot in (self.telegram, self.bale):
            for method, args in ((bot.send_contact, (42, "000", "Fixture")), (bot.send_location, (42, 0, 0))):
                for invalid in (False, "1", 1.0, -1, 0):
                    with self.assertRaises((TypeError, ValueError)):
                        await method(*args, message_thread_id=invalid)
                if bot is self.bale:
                    with self.assertRaisesRegex(TypeError, "only on Telegram"):
                        await method(*args, message_thread_id=9)
        for bad in ({"is_topic_message": True}, {"is_topic_message": False},
                    {"message_thread_id": True}, {"message_thread_id": -1},
                    {"message_thread_id": "7"}, {"message_thread_id": 0},
                    {"direct_messages_topic": {"topic_id": 8}}):
            for method, args in self.bound_operations(self.message(self.telegram, **bad)):
                with self.assertRaises((TypeError, ValueError)):
                    await method(*args)
        for method, args in self.bound_operations(self.message(self.bale, message_thread_id=7)):
            with self.assertRaisesRegex(ValueError, "topic"):
                await method(*args)
        self.assertEqual(self.posts, [])

    async def test_contradictory_receipt_topic_errors_without_retry(self):
        message = self.message(self.telegram, message_thread_id=7)
        for fields in ({"message_thread_id": 8}, {"message_thread_id": True},
                       {"direct_messages_topic": {"topic_id": 7}}):
            self.override = fields
            for method, args in self.bound_operations(message):
                with self.assertRaises(bt.ResponseError):
                    await method(*args)
        self.assertEqual(len(self.posts), 12)

    async def test_ordinary_bale_telegram_and_legacy_adapter_send_no_new_kwargs(self):
        for bot in (self.telegram, self.bale):
            for method, args in self.bound_operations(self.message(bot)):
                await method(*args)
                self.assertNotIn("message_thread_id", self.posts[-1][2])
            await bot.send_contact(42, "000", "Fixture", message_thread_id=None)
            self.assertNotIn("message_thread_id", self.posts[-1][2])
        adapter = AsyncMock(spec=bt.Bot)
        for method, args in self.bound_operations(self.message(adapter)):
            await method(*args)
        for call in adapter.send_contact.await_args_list + adapter.send_location.await_args_list:
            self.assertNotIn("message_thread_id", call.kwargs)
        await self.telegram.call("sendContact", chat_id=42, phone_number="000", first_name="Fixture",
                                 message_thread_id=0)
        self.assertEqual(self.posts[-1][2]["message_thread_id"], 0)
