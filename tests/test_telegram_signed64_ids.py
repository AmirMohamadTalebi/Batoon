"""Deferred synthetic upper-bound fixtures across native typed ID paths."""
import json
from pathlib import Path
import tempfile
import unittest

import httpx

import batoon as bt


class TelegramSigned64IDTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []

        def transport(request):
            operation = request.url.path.rsplit("/", 1)[-1]
            body = json.loads(request.content)
            self.calls.append((operation, body, request.url.host))
            result = True
            if operation == "sendMessage":
                result = {"message_id": 8, "chat": {"id": 42}}
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    async def test_native_oversized_legacy_reply_topic_and_message_ids_before_io(self):
        huge = 2**63
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.jpg"
            cases = (
                (self.telegram.send_text, (42, "hello"), {"reply_to_message_id": huge}),
                (self.telegram.send_photo, (42, missing), {"reply_to_message_id": huge}),
                (self.telegram.send_photo, (42, missing), {"message_thread_id": huge}),
                (self.telegram.send_text, (42, "hello"), {"reply_parameters": {"message_id": huge}}),
                (self.telegram.send_dice, (42,), {"reply_to_message_id": huge}),
                (self.telegram.send_dice, (42,), {"message_thread_id": huge}),
                (self.telegram.send_poll, (42, "Q", ["A"]), {"message_thread_id": huge}),
                (self.telegram.send_chat_action, (42, "typing"), {"message_thread_id": huge}),
                (self.telegram.send_contact, (42, "1234", "A"), {"reply_to_message_id": huge}),
                (self.telegram.send_location, (42, 1.0, 2.0), {"message_thread_id": huge}),
                (self.telegram.send_media_group, (42, []), {"message_thread_id": huge}),
                (self.telegram.forward_message, (42, 7, huge), {}),
                (self.telegram.copy_message, (42, 7, 8), {"message_thread_id": huge}),
                (self.telegram.delete_message, (42, huge), {}),
                (self.telegram.pin_chat_message, (42, huge), {}),
                (self.telegram.stop_poll, (42, huge), {}),
                (self.telegram.set_message_reaction, (42, huge, "👍"), {}),
                (self.telegram.edit_forum_topic, (42, huge, "Test"), {}),
                (self.telegram.delete_forum_topic, (42, huge), {}),
            )
            for method, args, kwargs in cases:
                with self.subTest(method=method.__name__), self.assertRaisesRegex(ValueError, "must be positive"):
                    await method(*args, **kwargs)
        self.assertEqual(self.calls, [])

    async def test_boundary_and_raw_bale_semantics_preserved(self):
        valid = 2**63 - 1
        await self.telegram.delete_message(42, valid)
        await self.telegram.send_text(42, "hello", reply_to_message_id=valid)
        await self.telegram.call("deleteMessage", chat_id=42, message_id=2**63)
        await self.bale.delete_message(42, 2**63)
        await self.bale.edit_forum_topic(42, 2**63, "Test")
        self.assertEqual(self.calls[0][1]["message_id"], valid)
        self.assertEqual(self.calls[1][1]["reply_parameters"], {"message_id": valid})
        self.assertEqual(self.calls[2][1]["message_id"], 2**63)
        self.assertEqual(self.calls[3][1]["message_id"], 2**63)
        self.assertEqual(self.calls[4][1]["message_thread_id"], 2**63)
        self.assertEqual([host for _, _, host in self.calls], [
            "api.telegram.org", "api.telegram.org", "api.telegram.org", "tapi.bale.ai", "tapi.bale.ai"
        ])
