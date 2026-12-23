"""Deferred offline regressions for a read-only bound administrator lookup."""
import json
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt


class BoundChatAdministratorsTests(unittest.IsolatedAsyncioTestCase):
    async def test_bound_lookup_returns_typed_members_in_wire_order_from_one_request(self):
        calls = []
        raw = [
            {"status": "administrator", "user": {"id": 10}, "can_pin_messages": True},
            {"status": "creator", "user": {"id": 11}},
        ]

        def respond(request):
            calls.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": raw})

        http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        bot = bt.Bot("fixture", http_client=http)
        message = bt.Message.from_dict(bot, {"message_id": 9, "chat": {"id": -42},
                                            "message_thread_id": 7})
        members = await message.get_chat_administrators()
        self.assertTrue(all(isinstance(member, bt.ChatMember) for member in members))
        self.assertEqual([(member.status, member.user.id) for member in members],
                         [("administrator", 10), ("creator", 11)])
        self.assertIs(members[0].can_pin_messages, True)
        self.assertEqual(calls, [("getChatAdministrators", {"chat_id": -42})])

    async def test_bound_lookup_rejects_non_numeric_chat_before_calling_adapter(self):
        bot = AsyncMock(spec=bt.Bot)
        for malformed in ("-42", "@sample", False, 42.0, None):
            message = bt.Message(9, bt.Chat(malformed), None, {}, bot)
            with self.subTest(chat_type=type(malformed)):
                with self.assertRaisesRegex(TypeError, "integer chat ID"):
                    await message.get_chat_administrators()
        bot.get_chat_administrators.assert_not_called()
        receipt = []
        bot.get_chat_administrators.return_value = receipt
        message = bt.Message(9, bt.Chat(-42), None, {}, bot)
        self.assertIs(await message.get_chat_administrators(), receipt)
        bot.get_chat_administrators.assert_awaited_once_with(-42)
        self.assertEqual(len(bot.mock_calls), 1)
