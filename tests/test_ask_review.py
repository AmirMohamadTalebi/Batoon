"""Mock-only tests of explicit requests for Bale's opt-in review form."""
import json
import unittest

import httpx

import batoon as bt


class AskReviewTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.response = {"ok": True, "result": True}
        self.status = 200

        def handle(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.headers["content-type"], "application/json")
            self.calls.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            return httpx.Response(self.status, json=self.response)

        http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("synthetic-token", http_client=http)

    async def test_explicit_zero_delay_posts_only_documented_fields(self):
        self.assertIs(await self.bot.ask_review(42, 0), True)
        self.assertEqual(self.calls, [("askReview", {"user_id": 42, "delay_seconds": 0})])

    async def test_delay_is_sent_to_bale_and_boolean_is_preserved(self):
        self.response["result"] = False
        self.assertIs(await self.bot.ask_review(user_id=42, delay_seconds=3), False)
        self.assertEqual(self.calls, [("askReview", {"user_id": 42, "delay_seconds": 3})])

    async def test_both_fields_are_required_and_wrong_types_are_rejected(self):
        with self.assertRaisesRegex(TypeError, "delay_seconds"):
            await self.bot.ask_review(42)
        for invalid in (True, "42", None, 42.0):
            with self.subTest(user_id=invalid), self.assertRaisesRegex(TypeError, "user_id"):
                await self.bot.ask_review(invalid, 0)
        for invalid in (False, "0", None, 1.5):
            with self.subTest(delay=invalid), self.assertRaisesRegex(TypeError, "delay_seconds"):
                await self.bot.ask_review(42, invalid)
        with self.assertRaisesRegex(ValueError, "delay_seconds"):
            await self.bot.ask_review(42, -1)
        self.assertEqual(self.calls, [])

    async def test_nonboolean_result_is_an_error_not_a_success(self):
        for result in (1, "true", {"shown": True}, None):
            self.response["result"] = result
            with self.subTest(result=result), self.assertRaisesRegex(bt.ResponseError, "askReview"):
                await self.bot.ask_review(42, 0)
        self.assertEqual(len(self.calls), 4)

    async def test_api_limit_is_propagated_without_retry_or_fallback_message(self):
        self.status = 429
        self.response = {
            "ok": False, "error_code": 429, "description": "Synthetic rate limit",
            "parameters": {"retry_after": 4},
        }
        with self.assertRaises(bt.APIError) as caught:
            await self.bot.ask_review(42, 0)
        self.assertEqual(caught.exception.retry_after, 4)
        self.assertEqual(self.calls, [("askReview", {"user_id": 42, "delay_seconds": 0})])

    async def test_start_does_not_prompt_by_default(self):
        self.response["result"] = {"message_id": 3, "chat": {"id": 42}, "text": "\u0633\u0644\u0627\u0645"}
        app = bt.App(self.bot)

        @app.command("start")
        async def start(message: bt.Message) -> None:
            await message.reply("سلام")

        await app.dispatch({
            "update_id": 1, "message": {"message_id": 2, "chat": {"id": 42}, "text": "/start"},
        })
        self.assertEqual(self.calls, [("sendMessage", {
            "chat_id": 42, "text": "سلام", "reply_to_message_id": 2,
        })])
