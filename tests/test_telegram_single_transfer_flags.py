"""Native typed opt-in flags and bound transfer entry points keep default wire shape."""
import json
import unittest
from unittest.mock import patch

import httpx

import batoon as bt
from test_offline_network import block_external_network


class TelegramSingleTransferFlagsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.requests = []
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)

    def respond(self, request):
        method = request.url.path.rsplit("/", 1)[-1]
        data = json.loads(request.content)
        self.requests.append((method, data))
        result = {"message_id": 20}
        if method == "forwardMessage":
            result["chat"] = {"id": int(data["chat_id"])}
            if "message_thread_id" in data:
                result["message_thread_id"] = data["message_thread_id"]
        return httpx.Response(200, json={"ok": True, "result": result})

    def operations(self, bot):
        message = bt.Message.from_dict(bot, {"message_id": 12, "chat": {"id": 42, "type": "private"}})
        handle = bt.MessageHandle.from_message(message)
        return (
            (bot.forward_message, (-43, 42, 12)), (bot.copy_message, (-43, 42, 12)),
            (message.forward_to, (-43,)), (message.copy_to, (-43,)),
            (handle.forward_to, (-43,)), (handle.copy_to, (-43,)),
        )

    async def test_default_omitted_none_and_explicit_false_for_both_flags(self):
        bot = bt.Bot("SYNTHETIC", platform="telegram", http_client=self.http)
        base = {"chat_id": -43, "from_chat_id": 42, "message_id": 12}
        for op, args in self.operations(bot):
            await op(*args, message_thread_id=9, disable_notification=False, protect_content=True)
            self.assertEqual(self.requests[-1][1], {
                **base, "message_thread_id": 9, "disable_notification": False, "protect_content": True,
            })
            await op(*args, disable_notification=True, protect_content=False)
            self.assertEqual(self.requests[-1][1], {**base, "disable_notification": True, "protect_content": False})
            await op(*args, disable_notification=None, protect_content=None)
            self.assertEqual(self.requests[-1][1], base)
            await op(*args)
            self.assertEqual(self.requests[-1][1], base)

    async def test_all_nonboolean_flags_and_bale_explicit_false_reject_before_request(self):
        telegram = bt.Bot("SYNTHETIC", platform="telegram", http_client=self.http)
        bale = bt.Bot("SYNTHETIC", http_client=self.http)
        for flag in ("disable_notification", "protect_content"):
            for op, args in self.operations(telegram):
                for bad in (0, 1, "true", [], {}):
                    with self.assertRaisesRegex(TypeError, flag):
                        await op(*args, **{flag: bad})
            for op, args in self.operations(bale):
                for value in (False, True):
                    with self.assertRaisesRegex(TypeError, "only on Telegram"):
                        await op(*args, **{flag: value})
        self.assertEqual(self.requests, [])

    async def test_bound_adapter_signature_unchanged_without_explicit_flags(self):
        bot = bt.Bot("SYNTHETIC", platform="telegram", http_client=self.http)
        msg = bt.Message.from_dict(bot, {"message_id": 12, "chat": {"id": 42, "type": "private"}})
        handle = bt.MessageHandle.from_message(msg)
        with patch.object(bot, "copy_message", return_value=20) as adapter:
            self.assertEqual(await msg.copy_to(-43), 20)
            adapter.assert_awaited_once_with(-43, 42, 12)
            adapter.reset_mock()
            self.assertEqual(await handle.copy_to(-43, protect_content=False), 20)
            adapter.assert_awaited_once_with(-43, 42, 12, protect_content=False)
        self.assertEqual(self.requests, [])
