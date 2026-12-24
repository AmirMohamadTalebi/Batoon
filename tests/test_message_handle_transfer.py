import json
import unittest
from unittest.mock import patch

import httpx
import batoon as bt


class MessageHandleTransferTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.result = None

        def respond(request):
            method = request.url.path.rsplit("/", 1)[-1]
            self.calls.append((method, json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": self.result})
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("SYNTHETIC_TRANSFER", http_client=self.http)

    async def test_saved_source_native_forward_and_copy_without_topic_override(self):
        handle = bt.MessageHandle(self.bot, chat_id=-42, message_id=8, thread_id=3)
        self.assertEqual(self.calls, [])
        self.result = {"message_id": 11, "chat": {"id": -43}}
        forwarded = await handle.forward_to("-0043")
        self.assertIsInstance(forwarded, bt.Message)
        self.assertEqual((forwarded.chat_id, forwarded.message_id), (-43, 11))
        self.result = {"message_id": 12}
        self.assertEqual(await handle.copy_to(-44), 12)
        self.assertEqual(self.calls, [
            ("forwardMessage", {"chat_id": "-0043", "from_chat_id": -42, "message_id": 8}),
            ("copyMessage", {"chat_id": -44, "from_chat_id": -42, "message_id": 8}),
        ])
        self.assertEqual((handle.chat_id, handle.message_id, handle.thread_id), (-42, 8, 3))

    async def test_native_preflight_and_invalid_receipts_no_retry(self):
        handle = bt.MessageHandle(self.bot, chat_id=-42, message_id=8)
        for destination in (False, None, "", "PRIVATE\ud800"):
            for method in (handle.forward_to, handle.copy_to):
                with self.assertRaises((TypeError, ValueError)) as caught:
                    await method(destination)
                self.assertNotIn("PRIVATE", str(caught.exception))
        with self.assertRaises(TypeError):
            await handle.forward_to(-43, message_thread_id=9)
        with self.assertRaises(TypeError):
            await handle.copy_to(-43, from_chat_id=-99)
        self.assertEqual(self.calls, [])
        self.result = {"message_id": 11, "chat": {"id": -99}}
        with self.assertRaises(bt.ResponseError):
            await handle.forward_to(-43)
        self.result = {"message_id": True}
        with self.assertRaises(bt.ResponseError):
            await handle.copy_to(-43)
        self.assertEqual(len(self.calls), 2)

    async def test_delegate_preserves_adapter_contract_and_primary_error(self):
        class CustomBot(bt.Bot):
            pass

        bot = CustomBot("SYNTHETIC_CUSTOM", http_client=self.http)
        handle = bt.MessageHandle(bot, chat_id=-42, message_id=8)
        known = bt.Message.from_dict(bot, {"message_id": 12, "chat": {"id": -43}})
        with patch.object(bot, "forward_message", return_value=known) as forward:
            self.assertIs(await handle.forward_to(-43), known)
            forward.assert_awaited_once_with(-43, -42, 8)
        primary = RuntimeError("synthetic copy failure")
        with patch.object(bot, "copy_message", side_effect=primary) as copy:
            with self.assertRaises(RuntimeError) as caught:
                await handle.copy_to(-43)
            self.assertIs(caught.exception, primary)
            copy.assert_awaited_once_with(-43, -42, 8)
        self.assertFalse(self.calls)
