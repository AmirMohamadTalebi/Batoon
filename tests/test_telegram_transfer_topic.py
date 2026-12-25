"""Deferred offline regressions for explicit Telegram transfer destinations."""
import json
import unittest
from unittest.mock import patch

import batoon as bt
import httpx
from test_offline_network import block_external_network


class TelegramTransferTopicTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.posts = []
        self.override = {}

        def fake_api(request):
            method = request.url.path.rsplit("/", 1)[-1]
            body = json.loads(request.content)
            self.posts.append((request.url.host, method, body))
            if method == "forwardMessage":
                result = {"message_id": 25, "chat": {"id": int(body["chat_id"])}}
                if "message_thread_id" in body:
                    result["message_thread_id"] = body["message_thread_id"]
                result.update(self.override)
            else:
                result = {"message_id": 25}
                result.update(self.override)
            return httpx.Response(200, json={"ok": True, "result": result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=http)

    @staticmethod
    def message(bot, **fields):
        return bt.Message.from_dict(bot, {"message_id": 12, "chat": {"id": 42, "type": "private"},
                                         "message_thread_id": 7, **fields})

    def operations(self, bot):
        message = self.message(bot)
        handle = bt.MessageHandle.from_message(message)
        return (
            (bot.forward_message, (-43, 42, 12)), (bot.copy_message, (-43, 42, 12)),
            (message.forward_to, (-43,)), (message.copy_to, (-43,)),
            (handle.forward_to, (-43,)), (handle.copy_to, (-43,)),
        )

    async def test_explicit_destination_not_inferred_source_topic(self):
        for method, args in self.operations(self.telegram):
            result = await method(*args, message_thread_id=9)
            host, wire_method, body = self.posts[-1]
            self.assertEqual(host, "api.telegram.org")
            self.assertEqual(body, {"chat_id": -43, "from_chat_id": 42,
                                    "message_id": 12, "message_thread_id": 9})
            if wire_method == "forwardMessage":
                self.assertEqual(result.message_thread_id, 9)
            else:
                self.assertEqual(result, 25)
            await method(*args)
            self.assertNotIn("message_thread_id", self.posts[-1][2])
            await method(*args, message_thread_id=None)
            self.assertNotIn("message_thread_id", self.posts[-1][2])

    async def test_invalid_topics_and_bale_rejected_before_io(self):
        for method, args in self.operations(self.telegram):
            for bad in (True, "9", 9.0, {}, -1, 0):
                with self.assertRaises((ValueError, TypeError)):
                    await method(*args, message_thread_id=bad)
        for method, args in self.operations(self.bale):
            with self.assertRaisesRegex(TypeError, "only on Telegram"):
                await method(*args, message_thread_id=9)
        self.assertEqual(self.posts, [])
        for method, args in self.operations(self.bale):
            await method(*args)
            self.assertEqual(self.posts[-1][0], "tapi.bale.ai")
            self.assertNotIn("message_thread_id", self.posts[-1][2])

    async def test_forward_receipt_checks_explicit_topic_and_no_retry(self):
        for override in ({"message_thread_id": 8}, {"message_thread_id": True},
                         {"chat": {"id": -44}}, {"direct_messages_topic": {"topic_id": 9}}):
            self.override = override
            with self.assertRaises(bt.ResponseError):
                await self.telegram.forward_message(-43, 42, 12, message_thread_id=9)
        self.assertEqual(len(self.posts), 4)
        self.override = {"message_thread_id": None, "message_id": 0}
        # Partial response: no positive evidence of delivery or of the topic.
        self.assertEqual((await self.telegram.forward_message(-43, 42, 12, message_thread_id=9)).message_id, 0)
        self.override = {"message_id": 0}
        self.assertEqual(await self.telegram.copy_message(-43, 42, 12, message_thread_id=9), 0)

    async def test_legacy_adapter_positional_contract_and_raw_unchanged(self):
        message = self.message(self.telegram)
        handle = bt.MessageHandle.from_message(message)
        with patch.object(self.telegram, "forward_message", return_value=message) as forward:
            self.assertIs(await handle.forward_to(-43), message)
            forward.assert_awaited_once_with(-43, 42, 12)
        with patch.object(self.telegram, "copy_message", return_value=25) as copy:
            self.assertEqual(await message.copy_to(-43), 25)
            copy.assert_awaited_once_with(-43, 42, 12)
        with self.assertRaisesRegex(ValueError, "ordinary Telegram chat"):
            await self.message(self.telegram, guest_query_id="special").forward_to(-43, message_thread_id=9)
        self.assertEqual(self.posts, [])
        await self.telegram.call("copyMessage", chat_id=-43, from_chat_id=42, message_id=12,
                                 message_thread_id=0)
        self.assertEqual(self.posts[-1][2]["message_thread_id"], 0)
