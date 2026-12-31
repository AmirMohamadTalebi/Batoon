"""Native Bale Message review requests are explicit and private-sender-only."""
from dataclasses import replace
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import batoon as bt
from test_offline_network import block_external_network


class MessageAskReviewTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.requests = []
        self.result = True
        http = httpx.AsyncClient(transport=httpx.MockTransport(self.respond), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("SYNTHETIC-PRIVATE-BOT", http_client=http)
        self.telegram = bt.Bot("SYNTHETIC-PRIVATE-TG", http_client=http, platform="telegram")

    def respond(self, request):
        self.requests.append((request.url.host, request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
        return httpx.Response(200, json={"ok": True, "result": self.result})

    def message(self, bot=None, **override):
        return bt.Message.from_dict(self.bot if bot is None else bot, {
            "message_id": 3, "chat": {"type": "private", "id": 142},
            "from": {"id": 142, "is_bot": False}, "text": "private-text", **override,
        })

    async def test_only_explicit_lookup_posts_current_private_user_and_delay(self):
        msg = self.message()
        self.assertEqual(self.requests, [])
        self.assertIs(await msg.ask_review(), True)
        self.result = False
        self.assertIs(await msg.ask_review(5), False)
        self.assertEqual(self.requests, [
            ("tapi.bale.ai", "askReview", {"user_id": 142, "delay_seconds": 0}),
            ("tapi.bale.ai", "askReview", {"user_id": 142, "delay_seconds": 5}),
        ])

    async def test_identity_context_and_forged_bindings_are_rejected_locally(self):
        native = self.message()
        cases = [
            self.message(self.telegram), self.message(**{"from": None}),
            self.message(**{"from": {"id": 143, "is_bot": False}}),
            self.message(**{"from": {"id": 142, "is_bot": True}}),
            self.message(**{"from": {"id": 142, "is_bot": 0}}),
            self.message(**{"from": {"id": 142}}),
            self.message(**{"from": {"id": "142", "is_bot": False}}),
            self.message(chat={"id": 142}),
            self.message(chat={"id": 142, "type": "group"}),
            self.message(chat={"id": -142, "type": "private"}, **{"from": {"id": -142, "is_bot": False}}),
            self.message(message_id=0), self.message(message_id=True),
            replace(native, message_id=4), replace(native, chat=bt.Chat(143, "private")),
            replace(native, chat=bt.Chat(142, "group")),
            replace(native, raw={**native.raw, "chat": {"type": "private", "id": 999}}),
            self.message(sender_chat=None), self.message(forward_from={"id": 200}),
            self.message(forward_origin={"sender_user": {"id": 200}}),
            self.message(message_thread_id=7), self.message(via_bot={"id": 10}),
        ]
        for index, message in enumerate(cases):
            with self.subTest(index=index), self.assertRaises((TypeError, ValueError)) as caught:
                await message.ask_review()
            self.assertNotIn("private-text", str(caught.exception))
        with self.assertRaisesRegex(TypeError, "native"):
            await self.message(AsyncMock(spec=bt.Bot)).ask_review()
        for bad in (False, "1", None, 1.0, -1):
            with self.assertRaises((TypeError, ValueError)):
                await native.ask_review(bad)
        self.assertEqual(self.requests, [])

    async def test_adapter_must_return_an_exact_boolean_no_retry(self):
        with patch.object(self.bot, "ask_review", return_value=1) as native:
            with self.assertRaisesRegex(bt.ResponseError, "boolean"):
                await self.message().ask_review()
            native.assert_awaited_once_with(142, 0)
        self.assertEqual(self.requests, [])
