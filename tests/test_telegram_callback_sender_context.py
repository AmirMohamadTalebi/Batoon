"""Deferred, mock-only checks of ordinary Telegram callback actor/address guards."""
import json
import unittest
import httpx
import batoon as bt


def callback(**extra):
    return {"id": "synthetic", "data": "menu", "from": {"id": 71, "first_name": "Fixture", "is_bot": False},
            "message": {"message_id": 9, "date": 1, "chat": {"id": 42, "type": "private"}}, **extra}


class TelegramCallbackActorContextTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []
        def fake_api(request):
            self.posts.append((request.url.host, request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": True})
        client = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)
        self.app = bt.App(self.telegram)

    async def test_contradictory_actor_cannot_bind_state_or_context_sender(self):
        for marker in (None, {}, True, {"id": -42, "type": "channel"}):
            raw = callback(sender_chat=marker)
            update = self.app.parse_update({"update_id": 1, "callback_query": raw})
            query = update.callback_query
            self.assertIsNone(query.sender)
            self.assertIsNone(query.sender_id)
            self.assertEqual(query.chat_id, 42)
            self.assertIsNone(update.context().sender_id)
            with self.assertRaisesRegex(ValueError, "clicker ID"):
                self.app.state_for(query)
            with self.assertRaises(ValueError):
                self.app.state_for_update(update)
            self.assertTrue(await query.answer())
        self.assertEqual([method for _, method, _ in self.posts], ["answerCallbackQuery"]*4)
        ordinary = self.app.parse_update({"update_id": 2, "callback_query": callback()})
        self.assertEqual(ordinary.context().sender_id, 71)
        self.assertIsNotNone(self.app.state_for(ordinary.callback_query))
        bale = bt.CallbackQuery.from_dict(self.bale, callback(sender_chat=None))
        self.assertEqual(bale.sender_id, 71)

    async def test_malformed_attachment_coordinates_cannot_bind_context_or_state(self):
        for chat in ({"id": 42}, {"id": 0, "type": "private"}, {"id": 2**52, "type": "private"},
                     {"id": True, "type": "private"}, {"id": 42, "type": "unknown"}, None):
            raw = callback(message={"message_id": 9, "date": 1, "chat": chat})
            update = self.app.parse_update({"update_id": 1, "callback_query": raw})
            query = update.callback_query
            self.assertIsNone(query.message)
            self.assertIsNone(query.chat_id)
            self.assertIsNone(query.message_id)
            self.assertIsNone(update.context().chat_id)
            self.assertFalse(query.is_for_message(9, chat_id=42))
            with self.assertRaisesRegex(ValueError, "valid attached Message"):
                self.app.state_for(query)
            with self.assertRaises(ValueError):
                self.app.state_for_update(update)
            self.assertTrue(await query.answer())
        self.assertEqual([method for _, method, _ in self.posts], ["answerCallbackQuery"]*6)
        bale = bt.CallbackQuery.from_dict(self.bale, callback(message={"message_id": 9, "chat": {"id": 0}}))
        self.assertEqual(bale.chat_id, 0)

    async def test_native_key_lookup_does_not_invoke_custom_equality(self):
        class HostileKey:
            def __hash__(self):
                return hash("chat")

            def __eq__(self, other):
                raise AssertionError("custom key compared")

        query = bt.CallbackQuery.from_dict(self.telegram, callback(message={HostileKey(): {}, "date": 1, "message_id": 9}))
        self.assertIsNone(query.message)
        self.assertEqual(self.posts, [])

    def test_native_callback_message_correlation_requires_valid_topic_metadata(self):
        for fields in ({"is_topic_message": True}, {"is_topic_message": None},
                       {"is_topic_message": False, "message_thread_id": 3},
                       {"is_topic_message": "true", "message_thread_id": 3},
                       {"message_thread_id": -1}, {"message_thread_id": 2**63},
                       {"message_thread_id": True}):
            attachment = {**callback()["message"], **fields}
            query = bt.CallbackQuery.from_dict(self.telegram, callback(message=attachment))
            self.assertFalse(query.is_for_message(9, chat_id=42))
            self.assertFalse(query.is_for_message(9, chat_id=42, thread_id=3))
            self.assertIs(query.raw["message"], attachment)
        ordinary = bt.CallbackQuery.from_dict(self.telegram, callback())
        self.assertTrue(ordinary.is_for_message(9, chat_id=42))
        self.assertFalse(ordinary.is_for_message(9, chat_id=42, thread_id=3))
        topic = bt.CallbackQuery.from_dict(self.telegram, callback(
            message={**callback()["message"], "is_topic_message": True, "message_thread_id": 3}))
        self.assertTrue(topic.is_for_message(9, chat_id=42))
        self.assertTrue(topic.is_for_message(9, chat_id=42, thread_id=3))
        self.assertFalse(topic.is_for_message(9, chat_id=42, thread_id=4))
        legacy = bt.CallbackQuery.from_dict(self.bale, callback(
            message={**callback()["message"], "is_topic_message": False, "message_thread_id": 3}))
        self.assertTrue(legacy.is_for_message(9, chat_id=42, thread_id=3))
        self.assertEqual(self.posts, [])
