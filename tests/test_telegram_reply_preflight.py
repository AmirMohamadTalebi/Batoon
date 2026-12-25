"""Deferred explicit ordinary Telegram reply and topic selector fixtures."""
import json
from pathlib import Path
import tempfile
import unittest

import httpx

import batoon as bt


class TelegramReplyPreflightTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []

        def transport(request):
            operation = request.url.path.rsplit("/", 1)[-1]
            body = json.loads(request.content)
            self.calls.append((operation, body, request.url.host))
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 8, "chat": {"id": 42}, "message_thread_id": body.get("message_thread_id", 9),
            }})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    async def test_native_explicit_cross_chat_quote_and_same_chat_reply_unchanged(self):
        options = {
            "message_id": 7, "chat_id": "-00042", "allow_sending_without_reply": False,
            "quote": "synthetic quote",
        }
        original = dict(options)
        await self.telegram.send_text(42, "hello", reply_parameters=options)
        await self.telegram.send_photo(42, "synthetic-file-id", reply_parameters=options)
        self.assertEqual(options, original)
        await self.telegram.send_text(42, "hello", reply_parameters={
            "message_id": 7, "chat_id": "@example",
        })
        await self.telegram.send_text(42, "hello", reply_parameters={
            "message_id": 7, "allow_sending_without_reply": True,
        })
        await self.telegram.send_text(42, "hello", reply_parameters=None)
        self.assertEqual([body["reply_parameters"] for _, body, _ in self.calls], [
            original, original, {"message_id": 7, "chat_id": "@example"},
            {"message_id": 7, "allow_sending_without_reply": True}, None,
        ])

    async def test_native_invalid_reply_or_topic_before_network_and_file_open(self):
        invalid = (
            {"reply_parameters": {}},
            {"reply_parameters": {"message_id": 0}},
            {"reply_parameters": {"message_id": -1}},
            {"reply_parameters": {"message_id": 2**63}},
            {"reply_parameters": {"message_id": True}},
            {"reply_parameters": {"message_id": "7"}},
            {"reply_parameters": {"message_id": 7, "chat_id": "private-selector"}},
            {"reply_parameters": {"message_id": 7, "chat_id": None}},
            {"reply_parameters": {"message_id": 7, "chat_id": 0}},
            {"reply_parameters": {"message_id": 7, "allow_sending_without_reply": 1}},
            {"reply_parameters": {"message_id": 7, "allow_sending_without_reply": None}},
            {"reply_parameters": {"message_id": 7, "chat_id": "@example",
                                  "allow_sending_without_reply": True}},
            {"reply_parameters": {"message_id": 7, "ephemeral_message_id": None}},
            {"message_thread_id": 0},
            {"message_thread_id": -1},
            {"message_thread_id": True},
            {"message_thread_id": 2**63},
        )
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.jpg"
            for params in invalid:
                for method, content in ((self.telegram.send_text, "hello"), (self.telegram.send_photo, missing)):
                    with self.assertRaises((ValueError, TypeError)) as caught:
                        await method(42, content, **params)
                    self.assertNotIn("private-selector", str(caught.exception))
        self.assertEqual(self.calls, [])

    async def test_valid_legacy_translation_topic_raw_and_bale_preserved(self):
        await self.telegram.send_text(42, "hello", message_thread_id=9, reply_to_message_id=7)
        self.assertEqual(self.calls[-1][1]["reply_parameters"], {"message_id": 7})
        raw_reply = {"message_id": 0, "chat_id": "private-selector"}
        await self.telegram.send_message(42, "hello", reply_parameters=raw_reply, message_thread_id=0)
        await self.telegram.call("sendMessage", chat_id=42, text="hello", reply_parameters=raw_reply)
        await self.bale.send_text(42, "hello", reply_parameters=raw_reply, message_thread_id=0)
        self.assertEqual(self.calls[-3][1]["reply_parameters"], raw_reply)
        self.assertEqual(self.calls[-2][1]["reply_parameters"], raw_reply)
        self.assertEqual(self.calls[-1][1]["reply_parameters"], raw_reply)
        self.assertEqual(self.calls[-1][2], "tapi.bale.ai")
