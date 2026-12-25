"""Deferred, mock-only checks of explicit Telegram join-request actions."""
import json
import unittest

import httpx
import batoon as bt


class TelegramJoinActionsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []
        self.reply = {"ok": True, "result": True}

        def fake_api(request):
            self.posts.append((request.url.host, request.url.path.rsplit("/", 1)[-1],
                               json.loads(request.content)))
            return httpx.Response(200, json=self.reply)

        client = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)

    async def test_explicit_chat_and_user_wire_scope_and_boolean_receipt(self):
        self.assertIs(await self.telegram.approve_chat_join_request(-42, 71), True)
        self.reply = {"ok": True, "result": False}
        self.assertIs(await self.telegram.decline_chat_join_request("@synthetic", 73), False)
        self.assertEqual(self.posts, [
            ("api.telegram.org", "approveChatJoinRequest", {"chat_id": -42, "user_id": 71}),
            ("api.telegram.org", "declineChatJoinRequest", {"chat_id": "@synthetic", "user_id": 73}),
        ])
        await self.telegram.approve_chat_join_request("-42", 71)
        self.assertEqual(self.posts[-1][2], {"chat_id": "-42", "user_id": 71})
        self.reply = {"ok": True, "result": 1}
        with self.assertRaisesRegex(bt.ResponseError, "boolean result"):
            await self.telegram.approve_chat_join_request(-42, 71)
        self.assertEqual(len(self.posts), 4)

    async def test_bale_unsupported_and_invalid_inputs_preflight(self):
        class HostileString(str):
            def strip(self):
                raise AssertionError("custom string called")

        for method in (self.bale.approve_chat_join_request, self.bale.decline_chat_join_request):
            with self.assertRaisesRegex(ValueError, "only for Telegram"):
                await method(-42, 71)
        for method in (self.telegram.approve_chat_join_request, self.telegram.decline_chat_join_request):
            for chat_id in (True, None, 1.0, HostileString("@synthetic")):
                with self.assertRaises(TypeError):
                    await method(chat_id, 71)
            for chat_id in (0, 2**52, -(2**52), "0", "-0", "", "  @user", "http://example.test", "@",
                            str(2**52), "01", "@\ud800"):
                with self.assertRaises(ValueError):
                    await method(chat_id, 71)
            for user_id in (True, None, "71", 1.0):
                with self.assertRaises(TypeError):
                    await method(-42, user_id)
            for user_id in (0, -1, 2**52):
                with self.assertRaises(ValueError):
                    await method(-42, user_id)
        self.assertEqual(self.posts, [])

    async def test_raw_unchanged_and_api_rejection_not_retried(self):
        await self.bale.call("approveChatJoinRequest", chat_id=-42, user_id=71)
        self.assertEqual(self.posts[-1][0], "tapi.bale.ai")
        self.reply = {"ok": False, "error_code": 403, "description": "synthetic permission denied"}
        with self.assertRaises(bt.APIError):
            await self.telegram.decline_chat_join_request(-42, 71)
        self.assertEqual(len(self.posts), 2)
