"""Deferred mock-only tests for explicit Telegram topic markers and bound sends."""
import json
from pathlib import Path
import unittest

import httpx
import batoon as bt


class TelegramTopicMarkerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []

        def fake_api(request):
            body = json.loads(request.content)
            method = request.url.path.rsplit("/", 1)[-1]
            self.posts.append((request.url.host, method, body))
            result = True if method == "sendChatAction" else {
                "message_id": 17, "chat": {"id": 42, "type": "private"},
                **({"message_thread_id": body["message_thread_id"]} if "message_thread_id" in body else {}),
            }
            return httpx.Response(200, json={"ok": True, "result": result})

        client = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)

    def message(self, bot, **extra):
        return bt.Message.from_dict(bot, {"message_id": 7, "chat": {"id": 42, "type": "private"}, **extra})

    async def test_reported_marker_and_thread_are_independent(self):
        for marker in (True, False, 1, 0, "true", None):
            message = self.message(self.telegram, is_topic_message=marker, message_thread_id=9)
            self.assertIs(message.is_topic_message, True if marker is True else None)
            self.assertIs(bt.filters.topic_message.matches(message), marker is True)
            self.assertTrue(bt.filters.has_thread.matches(message))
        message = self.message(self.telegram, is_topic_message=True)
        self.assertTrue(bt.filters.topic_message.matches(message))
        self.assertFalse(bt.filters.has_thread.matches(message))
        self.assertIsNone(self.message(self.telegram, message_thread_id=9).is_topic_message)
        self.assertFalse(bt.filters.topic_message.matches(self.message(self.telegram, message_thread_id=9)))
        self.assertEqual(self.posts, [])

    async def test_unthreaded_never_matches_present_telegram_topic_marker(self):
        for marker in (True, False, None, 1, 0, "true", [], {}):
            for extra in ({}, {"message_thread_id": None}, {"message_thread_id": 0},
                          {"message_thread_id": 9}, {"message_thread_id": True}):
                self.assertFalse(bt.filters.unthreaded.matches(
                    self.message(self.telegram, is_topic_message=marker, **extra)))
        self.assertTrue(bt.filters.unthreaded.matches(self.message(self.telegram)))
        self.assertTrue(bt.filters.unthreaded.matches(self.message(self.telegram, message_thread_id=None)))
        self.assertFalse(bt.filters.unthreaded.matches(self.message(self.telegram, message_thread_id=9)))
        self.assertTrue(bt.filters.unthreaded.matches(self.message(self.bale, is_topic_message=True)))
        self.assertEqual(self.posts, [])

    async def test_present_topic_without_valid_id_fails_before_all_bound_sends(self):
        for extra in ({}, {"message_thread_id": None}, {"message_thread_id": 0},
                      {"message_thread_id": -1}, {"message_thread_id": True}, {"message_thread_id": "9"}):
            message = self.message(self.telegram, is_topic_message=True, **extra)
            for call in (lambda: message.answer("Synthetic"), lambda: message.reply("Synthetic"),
                         lambda: message.reply("Synthetic", message_thread_id=9),
                         lambda: message.answer_photo(Path("never-open.jpg")), message.typing,
                         lambda: message.answer_sticker("file-id")):
                with self.assertRaises((ValueError, TypeError)):
                    await call()
        self.assertEqual(self.posts, [])

    async def test_malformed_present_topic_marker_fails_closed_even_with_thread_id(self):
        for marker in (False, 0, 1, "", "true", [], {}, None):
            for extra in ({}, {"message_thread_id": 9}):
                message = self.message(self.telegram, is_topic_message=marker, **extra)
                self.assertIsNone(message.is_topic_message)
                self.assertFalse(bt.filters.topic_message.matches(message))
                for call in (lambda: message.answer("Synthetic"), lambda: message.reply("Synthetic"),
                             message.typing, lambda: message.answer_sticker("file-id")):
                    with self.assertRaisesRegex(ValueError, "topic marker"):
                        await call()
                self.assertIs(message.raw["is_topic_message"], marker)
        self.assertEqual(self.posts, [])

    async def test_valid_topic_and_ordinary_messages_keep_correct_wire_destination(self):
        topic = self.message(self.telegram, is_topic_message=True, message_thread_id=9)
        await topic.reply("Synthetic")
        await topic.typing()
        await self.message(self.telegram).answer("Synthetic")
        await self.message(self.telegram).typing()
        bale = self.message(self.bale, is_topic_message=True)
        self.assertIsNone(bale.is_topic_message)
        self.assertFalse(bt.filters.topic_message.matches(bale))
        await bale.answer("Synthetic")
        await bale.typing()
        self.assertEqual(self.posts, [
            ("api.telegram.org", "sendMessage", {"chat_id": 42, "text": "Synthetic", "message_thread_id": 9,
                                                  "reply_parameters": {"message_id": 7}}),
            ("api.telegram.org", "sendChatAction", {"chat_id": 42, "action": "typing", "message_thread_id": 9}),
            ("api.telegram.org", "sendMessage", {"chat_id": 42, "text": "Synthetic"}),
            ("api.telegram.org", "sendChatAction", {"chat_id": 42, "action": "typing"}),
            ("tapi.bale.ai", "sendMessage", {"chat_id": 42, "text": "Synthetic"}),
            ("tapi.bale.ai", "sendChatAction", {"chat_id": 42, "action": "typing"}),
        ])

    async def test_unsafe_telegram_topic_lookup_does_not_compare_custom_keys(self):
        class HostileKey:
            def __hash__(self):
                return hash("is_topic_message")

            def __eq__(self, other):
                raise AssertionError("custom key was compared")

        message = bt.Message(7, bt.Chat(42), None, {HostileKey(): True}, self.telegram)
        self.assertIsNone(message.is_topic_message)
        self.assertFalse(bt.filters.topic_message.matches(message))
        self.assertFalse(bt.filters.unthreaded.matches(message))
        with self.assertRaises(ValueError):
            await message.reply("Synthetic")
        with self.assertRaises(ValueError):
            await message.typing()
        self.assertEqual(self.posts, [])
