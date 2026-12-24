import json
import unittest
from dataclasses import replace
from unittest.mock import patch

import httpx
import batoon as bt


class MessageHandleReplyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.result = {"message_id": 11, "chat": {"id": -42}, "message_thread_id": 3}

        def respond(request):
            self.calls.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": self.result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic-handle-reply", http_client=self.http)

    async def test_native_bound_destination_topic_reply_and_markup(self):
        handle = bt.MessageHandle(self.bot, chat_id=-42, message_id=8, thread_id=3)
        sent = await handle.reply_text("hello", reply_markup=bt.ReplyKeyboardMarkup(["next"]))
        self.assertEqual((sent.chat_id, sent.message_id), (-42, 11))
        self.result = {"message_id": 12, "chat": {"id": -42}}
        await handle.reply_text("again")
        await bt.MessageHandle(self.bot, chat_id=-42, message_id=8).reply_text("plain", reply_markup=None)
        self.assertEqual(self.calls, [
            ("sendMessage", {"chat_id": -42, "text": "hello", "reply_to_message_id": 8,
                             "message_thread_id": 3, "reply_markup": {"keyboard": [["next"]]}}),
            ("sendMessage", {"chat_id": -42, "text": "again", "reply_to_message_id": 8, "message_thread_id": 3}),
            ("sendMessage", {"chat_id": -42, "text": "plain", "reply_to_message_id": 8}),
        ])

    async def test_preflight_bad_receipts_and_no_override(self):
        handle = bt.MessageHandle(self.bot, chat_id=-42, message_id=8, thread_id=3)
        for text in (None, "", " ", "PRIVATE\ud800"):
            with self.assertRaises((TypeError, ValueError)) as caught:
                await handle.reply_text(text)
            self.assertNotIn("PRIVATE", str(caught.exception))
        with self.assertRaises(TypeError):
            await handle.reply_text("hi", reply_markup=[])
        for options in ({"chat_id": -99}, {"reply_to_message_id": 99}, {"message_thread_id": 99}):
            with self.assertRaises(TypeError):
                await handle.reply_text("hi", **options)
        self.assertEqual(self.calls, [])
        for result in ({"message_id": 11, "chat": {"id": -99}},
                       {"message_id": 11, "chat": {"id": -42}, "message_thread_id": 4}):
            self.result = result
            with self.assertRaises(bt.ResponseError):
                await handle.reply_text("hello")
        self.assertEqual(len(self.calls), 2)

    async def test_custom_bot_typed_receipt_checked_and_original_error_preserved(self):
        class CustomBot(bt.Bot):
            pass

        bot = CustomBot("synthetic-adapter", http_client=self.http)
        handle = bt.MessageHandle(bot, chat_id=-42, message_id=8, thread_id=3)
        valid = bt.Message.from_dict(bot, {"message_id": 11, "chat": {"id": -42}})
        with patch.object(bot, "send_text", return_value=valid) as send:
            self.assertIs(await handle.reply_text("hello"), valid)
            send.assert_awaited_once_with(-42, "hello", reply_to_message_id=8, message_thread_id=3)
        for bad in (False, replace(valid, raw={"message_id": 99}),
                    replace(valid, raw={"chat": {"id": -99}}),
                    replace(valid, raw={"message_thread_id": 4})):
            with patch.object(bot, "send_text", return_value=bad) as send:
                with self.assertRaises(bt.ResponseError):
                    await handle.reply_text("hello")
                send.assert_awaited_once()
        primary = RuntimeError("synthetic adapter error")
        with patch.object(bot, "send_text", side_effect=primary) as send:
            with self.assertRaises(RuntimeError) as caught:
                await handle.reply_text("hello")
        self.assertIs(caught.exception, primary)
        send.assert_awaited_once()
        self.assertEqual(self.calls, [])
