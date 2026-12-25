"""Deferred mock-only tests for platform-specific linked-chat response fields."""
import json
import unittest

import httpx

import batoon as bt


class TelegramLinkedChatTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []

        def fake_api(request):
            self.posts.append((request.url.host, request.url.path.rsplit("/", 1)[-1],
                               json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": self.payload})

        client = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)
        self.payload = {"id": -42, "type": "channel", "linked_chat_id": -1001234567890}

    async def test_telegram_integer_is_typed_text_and_raw_integer(self):
        chat = await self.telegram.get_chat(-42)
        self.assertEqual(self.posts, [("api.telegram.org", "getChat", {"chat_id": -42})])
        self.assertEqual(chat.linked_chat_id, "-1001234567890")
        self.assertEqual(chat.raw, self.payload)
        self.assertIs(type(chat.raw["linked_chat_id"]), int)
        self.assertNotIn("-1001234567890", repr(chat))
        self.assertIsNone(bt.ChatFullInfo.from_dict(self.payload).linked_chat_id)
        self.assertEqual(await self.telegram.call("getChat", chat_id=-42), self.payload)
        for boundary in (1, -(2**52 - 1), 2**52 - 1):
            self.payload["linked_chat_id"] = boundary
            self.assertEqual((await self.telegram.get_chat(-42)).linked_chat_id, str(boundary))

    async def test_malformed_or_absent_telegram_linked_chat_is_unknown(self):
        for value in (True, False, 0, 1.0, "-123", "", [], {}, None, 2**52, -(2**52)):
            self.payload["linked_chat_id"] = value
            chat = await self.telegram.get_chat(-42)
            self.assertIsNone(chat.linked_chat_id)
            self.assertEqual(chat.raw, self.payload)
        del self.payload["linked_chat_id"]
        self.assertIsNone((await self.telegram.get_chat(-42)).linked_chat_id)

    async def test_bale_and_direct_model_contract_unchanged(self):
        for value, expected in (("-123", "-123"), (-123, None)):
            self.payload["linked_chat_id"] = value
            chat = await self.bale.get_chat(-42)
            self.assertEqual(self.posts[-1][0], "tapi.bale.ai")
            self.assertEqual(chat.linked_chat_id, expected)
            self.assertEqual(chat.raw, self.payload)
            self.assertEqual(bt.ChatFullInfo.from_dict(self.payload).linked_chat_id, expected)
