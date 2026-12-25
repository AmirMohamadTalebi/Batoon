"""Deferred offline regression coverage for explicitly targeted Telegram messages."""
import json
import unittest

import httpx

import batoon as bt


class TelegramExplicitMessageIdTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []

        def fake_api(request):
            method = request.url.path.rsplit("/", 1)[-1]
            body = json.loads(request.content)
            self.posts.append((request.url.host, method, body))
            if method == "forwardMessage":
                result = {"message_id": 0, "chat": {"id": body["chat_id"]}}
            elif method == "copyMessage":
                result = {"message_id": 0}
            else:
                result = True
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)

    @staticmethod
    def operations(bot):
        return ((bot.delete_message, (42,)), (bot.pin_chat_message, (42,)),
                (bot.unpin_chat_message, (42,)), (bot.forward_message, (42, 43)),
                (bot.copy_message, (42, 43)))

    async def test_invalid_telegram_message_ids_never_send_wire_requests(self):
        class IntSubtype(int):
            pass

        for method, args in self.operations(self.telegram):
            for value in (0, -1, True, 4.0, "4", IntSubtype(4)):
                with self.subTest(method=method.__name__, value=value):
                    error = ValueError if type(value) is int else TypeError
                    with self.assertRaisesRegex(error, "message_id"):
                        await method(*args, value)
        self.assertEqual(self.posts, [])

    async def test_positive_typed_and_legacy_bale_zero_and_raw_escape(self):
        for bot, value in ((self.telegram, 12), (self.bale, 0)):
            for method, args in self.operations(bot):
                result = await method(*args, value)
                if method.__name__ == "forward_message":
                    self.assertEqual(result.message_id, 0)
                elif method.__name__ == "copy_message":
                    self.assertEqual(result, 0)
                else:
                    self.assertIs(result, True)
        await self.telegram.call("deleteMessage", chat_id=42, message_id=0)
        self.assertEqual([(host, body["message_id"]) for host, _, body in self.posts],
                         [("api.telegram.org", 12)] * 5 + [("tapi.bale.ai", 0)] * 5
                         + [("api.telegram.org", 0)])

    def test_telegram_handle_rejects_chat_zero_and_preserves_both_valid_signs(self):
        for invalid in (0, 2**52, -(2**52)):
            with self.assertRaisesRegex(ValueError, "nonzero chat ID"):
                bt.MessageHandle(self.telegram, chat_id=invalid, message_id=12)
            with self.assertRaisesRegex(ValueError, "nonzero chat ID"):
                bt.MessageHandle.from_dict(self.telegram, {
                    "schema_version": 2, "platform": "telegram", "chat_id": invalid,
                    "message_id": 12, "thread_id": None,
                })
            raw = {"message_id": 12, "chat": {"id": invalid}}
            with self.assertRaisesRegex(ValueError, "nonzero.*chat ID"):
                bt.MessageHandle.from_message(bt.Message.from_dict(self.telegram, raw))
        for chat_id in (-(2**52)+1, -10042, 42, 2**52-1):
            handle = bt.MessageHandle(self.telegram, chat_id=chat_id, message_id=12)
            self.assertEqual(bt.MessageHandle.from_dict(self.telegram, handle.to_dict()).chat_id, chat_id)
        bale = bt.MessageHandle(self.bale, chat_id=0, message_id=0)
        self.assertEqual(bt.MessageHandle.from_dict(self.bale, bale.to_dict()).chat_id, 0)
        self.assertEqual(self.posts, [])

    def test_native_handle_capture_uses_same_identity_validation_as_bound_actions(self):
        for raw in (
            {"chat": {"id": 43, "type": "private"}},
            {"chat": {"id": 42, "type": "group"}},
            {"chat": {"id": 42}},
            {"chat": {"type": "private"}},
            {"chat": {"id": 42, "type": "unknown"}},
            {"message_id": True},
            {"message_id": 13},
        ):
            message = bt.Message(12, bt.Chat(42, "private"), None, raw, self.telegram)
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                bt.MessageHandle.from_message(message)
        for raw in ({}, {"chat": {"id": 42, "type": "private"}, "message_id": 12}):
            message = bt.Message(12, bt.Chat(42, "private"), None, raw, self.telegram)
            handle = bt.MessageHandle.from_message(message)
            self.assertEqual((handle.chat_id, handle.message_id), (42, 12))
        # A Bale v1 saved address retains the signed-64 range and historical
        # type-agnostic capture behavior.
        for value in (-(2**63), 2**63-1):
            message = bt.Message(12, bt.Chat(value), None, {"chat": {"id": value}}, self.bale)
            handle = bt.MessageHandle.from_message(message)
            self.assertEqual(bt.MessageHandle.from_dict(self.bale, handle.to_dict()).chat_id, value)
        self.assertEqual(self.posts, [])
