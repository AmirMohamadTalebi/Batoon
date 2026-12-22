"""Explicit bot exit tests with no real group or network calls."""
import json
import unittest

import httpx

import batoon as bt


class LeaveChatTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.response = {"ok": True, "result": True}
        self.status = 200

        def handle(request: httpx.Request) -> httpx.Response:
            self.calls.append((
                request.method,
                request.url.path.rsplit("/", 1)[-1],
                json.loads(request.content),
            ))
            return httpx.Response(self.status, json=self.response)

        http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("synthetic-token", http_client=http)

    async def test_explicit_call_sends_one_documented_post(self):
        self.assertIs(await self.bot.leave_chat(-42), True)
        self.assertEqual(self.calls, [("POST", "leaveChat", {"chat_id": -42})])

    async def test_channel_username_and_false_result_are_preserved(self):
        self.response["result"] = False
        self.assertIs(await self.bot.leave_chat("@example"), False)
        self.assertEqual(self.calls, [("POST", "leaveChat", {"chat_id": "@example"})])

    async def test_invalid_destinations_rejected_before_transport(self):
        for invalid in (True, None, 5.5, []):
            with self.subTest(chat_id=invalid), self.assertRaisesRegex(TypeError, "chat_id"):
                await self.bot.leave_chat(invalid)
        with self.assertRaisesRegex(ValueError, "chat_id"):
            await self.bot.leave_chat(" \t")
        self.assertEqual(self.calls, [])

    async def test_unexpected_result_rejected_without_coercion(self):
        for invalid in (1, "true", None, {}):
            self.response["result"] = invalid
            with self.subTest(result=invalid), self.assertRaisesRegex(
                bt.ResponseError, "leaveChat did not return a boolean result",
            ):
                await self.bot.leave_chat(-42)
        self.assertEqual(len(self.calls), 4)

    async def test_api_rejection_does_not_retry(self):
        self.status = 403
        self.response = {"ok": False, "error_code": 403, "description": "Synthetic rejection"}
        with self.assertRaises(bt.APIError) as caught:
            await self.bot.leave_chat(-42)
        self.assertEqual(caught.exception.error_code, 403)
        self.assertEqual(self.calls, [("POST", "leaveChat", {"chat_id": -42})])

    async def test_lifecycle_does_not_leave_any_chat(self):
        async with self.bot:
            pass
        self.assertEqual(self.calls, [])
