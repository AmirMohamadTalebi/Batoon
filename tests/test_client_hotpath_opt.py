"""Deferred equivalence fixtures for no-op reply-copy and native seam optimization."""
import json
import unittest
from unittest.mock import patch

import httpx

import batoon as bt
from batoon import client


class ClientHotPathOptimizationTests(unittest.IsolatedAsyncioTestCase):
    async def test_untranslated_local_dicts_skip_copy_and_legacy_conflict_still_fails(self):
        requests = []

        def respond(request):
            body = json.loads(request.content)
            operation = request.url.path.rsplit("/", 1)[-1]
            requests.append((operation, body))
            result = {"message_id": 8, "chat": {"id": 42}}
            if operation == "sendDice":
                result["dice"] = {"emoji": "🎲", "value": 4}
            if operation == "sendMediaGroup":
                result = [dict(result, message_id=8), dict(result, message_id=9)]
            return httpx.Response(200, json={"ok": True, "result": result})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            bot = bt.Bot("synthetic", platform="telegram", http_client=http)
            with patch.object(client, "_telegram_reply_parameters",
                              wraps=client._telegram_reply_parameters) as translate:
                await bot.send_text(42, "hello")
                await bot.send_text(42, "hello", reply_parameters={"message_id": 7})
                await bot.send_dice(42)
                await bot.send_media_group(42, [bt.AlbumPhoto("synthetic-1"), bt.AlbumPhoto("synthetic-2")])
                self.assertEqual(translate.call_count, 0)
                await bot.send_text(42, "hello", reply_to_message_id=7)
                await bot.send_text(42, "hello", reply_to_message_id=None)
                with self.assertRaisesRegex(TypeError, "Do not combine"):
                    await bot.send_text(42, "hello", reply_to_message_id=7,
                                        reply_parameters={"message_id": 8})
                self.assertEqual(translate.call_count, 3)
        self.assertNotIn("reply_parameters", requests[0][1])
        self.assertEqual(requests[1][1]["reply_parameters"], {"message_id": 7})
        self.assertNotIn("reply_parameters", requests[2][1])
        self.assertNotIn("reply_parameters", requests[3][1])
        self.assertEqual(requests[4][1]["reply_parameters"], {"message_id": 7})
        self.assertNotIn("reply_to_message_id", requests[5][1])
        self.assertNotIn("reply_parameters", requests[5][1])

    async def test_native_identity_checked_after_live_instance_override(self):
        calls = []

        def respond(request):
            calls.append(request)
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 8, "chat": {"id": 42},
            }})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            bot = bt.Bot("synthetic", platform="telegram", http_client=http)
            self.assertTrue(client._native_telegram_private_path(bot, send_message=True))
            with patch.object(bot, "send_message", return_value={"message_id": 9, "chat": {"id": 42}}) as send:
                self.assertFalse(client._native_telegram_private_path(bot, send_message=True))
                self.assertTrue(client._native_telegram_private_path(bot))
                self.assertEqual((await bot.send_text(42, "hello")).message_id, 9)
                send.assert_awaited_once_with(42, "hello")
            self.assertTrue(client._native_telegram_private_path(bot, send_message=True))
        self.assertEqual(calls, [])
