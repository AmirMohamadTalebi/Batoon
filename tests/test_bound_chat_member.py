"""Deferred offline regressions for a bound lookup of a selected chat member."""
import json
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt


class BoundChatMemberTests(unittest.IsolatedAsyncioTestCase):
    async def test_bound_lookup_uses_selected_user_and_current_whole_chat_once(self):
        calls = []

        def respond(request):
            params = json.loads(request.content)
            calls.append((request.url.path.rsplit("/", 1)[-1], params))
            return httpx.Response(200, json={"ok": True, "result": {
                "status": "administrator", "user": {"id": 10}, "can_pin_messages": True,
            }})

        http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        bot = bt.Bot("fixture", http_client=http)
        message = bt.Message.from_dict(bot, {"message_id": 9, "chat": {"id": -42},
                                            "from": {"id": 99, "is_bot": False},
                                            "message_thread_id": 7})
        member = await message.get_chat_member(10)
        self.assertIsInstance(member, bt.ChatMember)
        self.assertEqual((member.status, member.user.id), ("administrator", 10))
        self.assertIs(member.can_pin_messages, True)
        self.assertEqual(calls, [("getChatMember", {"chat_id": -42, "user_id": 10})])

    async def test_exact_integer_ids_required_before_invoking_adapter(self):
        bot = AsyncMock(spec=bt.Bot)
        for malformed in ("-42", "@sample", False, 42.0, None):
            message = bt.Message(9, bt.Chat(malformed), None, {}, bot)
            with self.subTest(chat_type=type(malformed)):
                with self.assertRaisesRegex(TypeError, "integer chat ID"):
                    await message.get_chat_member(10)
        message = bt.Message(9, bt.Chat(-42), None, {}, bot)
        for malformed in ("10", False, 10.0, None):
            with self.subTest(user_type=type(malformed)):
                with self.assertRaisesRegex(TypeError, "user_id"):
                    await message.get_chat_member(malformed)
        bot.get_chat_member.assert_not_called()
        receipt = bt.ChatMember("member", bt.User(10))
        bot.get_chat_member.return_value = receipt
        self.assertIs(await message.get_chat_member(10), receipt)
        bot.get_chat_member.assert_awaited_once_with(-42, 10)
        self.assertEqual(len(bot.mock_calls), 1)
