"""Typed direct text sending; all exchanges use HTTPX MockTransport."""
import json
import unittest
from unittest.mock import patch

import httpx

import batoon as bt


class ExampleMessage(bt.Message):
    """Keep checking the existing reply() subtype contract."""


class SendTextTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.status = 200
        self.result = {
            "message_id": 24, "chat": {"id": 42, "type": "private"}, "text": "نمونه",
            "extra_wire_field": {"untouched": [1, None, "آ"]},
        }
        self.payload = {"ok": True, "result": self.result}

        def handle(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.method, "POST")
            self.calls.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            if request.url.path.endswith("/editMessageText"):
                return httpx.Response(200, json={"ok": True, "result": True})
            return httpx.Response(self.status, json=self.payload)

        http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("synthetic-token", http_client=http)

    async def test_typed_direct_call_and_kwargs_use_one_existing_send_message(self):
        menu = bt.ReplyKeyboardMarkup().row("راهنما")
        with patch.object(self.bot, "send_message", wraps=self.bot.send_message) as wrapped:
            sent = await self.bot.send_text(
                "@example", "نمونه", reply_to_message_id=11, message_thread_id=12, reply_markup=menu,
            )
        wrapped.assert_awaited_once_with(
            "@example", "نمونه", reply_to_message_id=11, message_thread_id=12, reply_markup=menu,
        )
        self.assertIsInstance(sent, bt.Message)
        self.assertEqual(sent.raw, self.result)
        self.assertEqual((sent.message_id, sent.chat.id, sent.update_id), (24, 42, None))
        self.assertEqual(self.calls, [("sendMessage", {
            "chat_id": "@example", "text": "نمونه", "reply_to_message_id": 11,
            "message_thread_id": 12, "reply_markup": {"keyboard": [["راهنما"]]},
        })])

    async def test_direct_text_result_can_edit_the_sent_message_without_manual_reconstruction(self):
        sent = await self.bot.send_text(42, "نمونه")
        self.assertIs(await sent.edit_text("ویرایش شد"), True)
        self.assertEqual(self.calls, [
            ("sendMessage", {"chat_id": 42, "text": "نمونه"}),
            ("editMessageText", {"chat_id": 42, "message_id": 24, "text": "ویرایش شد"}),
        ])

    async def test_bad_success_shapes_are_rejected_once_without_coercion(self):
        invalid_results = (
            None, False, ["not a message"], {"message_id": 24}, {"chat": {"id": 42}},
            {"message_id": True, "chat": {"id": 42}}, {"message_id": 24, "chat": {"id": "42"}},
        )
        for raw in invalid_results:
            with self.subTest(result=raw):
                self.payload["result"] = raw
                before = len(self.calls)
                with self.assertRaisesRegex(bt.ResponseError, "sendMessage"):
                    await self.bot.send_text(42, "نمونه")
                self.assertEqual(self.calls[before:], [("sendMessage", {"chat_id": 42, "text": "نمونه"})])

    async def test_raw_send_message_still_preserves_partial_dicts(self):
        for raw in ({"message_id": 24, "legacy": {}}, {}):
            self.payload["result"] = raw
            self.assertEqual(await self.bot.send_message(42, "نمونه"), raw)
        self.assertEqual([method for method, _ in self.calls], ["sendMessage", "sendMessage"])

    async def test_existing_reply_subclass_and_reply_defaults_unchanged(self):
        inbound = ExampleMessage.from_dict(self.bot, {
            "message_id": 12, "chat": {"id": 42}, "message_thread_id": 13,
        }, update_id=22)
        sent = await inbound.reply("نمونه")
        self.assertIs(type(sent), ExampleMessage)
        self.assertEqual(sent.raw, self.result)
        self.assertIsNone(sent.update_id)
        self.assertEqual(self.calls, [("sendMessage", {
            "chat_id": 42, "text": "نمونه", "reply_to_message_id": 12, "message_thread_id": 13,
        })])

    async def test_api_rejection_propagates_without_retry(self):
        self.status = 429
        self.payload = {
            "ok": False, "error_code": 429, "description": "Synthetic rate limit",
            "parameters": {"retry_after": 8},
        }
        with self.assertRaises(bt.APIError) as error:
            await self.bot.send_text(42, "نمونه")
        self.assertEqual(error.exception.retry_after, 8)
        self.assertEqual(self.calls, [("sendMessage", {"chat_id": 42, "text": "نمونه"})])
