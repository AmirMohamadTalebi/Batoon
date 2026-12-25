"""Deferred offline coverage of Telegram-specific chat actions and topic targeting."""
import json
import unittest

import httpx

import batoon as bt


class TelegramChatActionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []

        def fake_api(request):
            self.assertTrue(request.url.path.endswith("/sendChatAction"))
            self.posts.append((request.url.host, json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": True})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=self.http, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)

    def message(self, bot, **extra):
        return bt.Message.from_dict(bot, {"message_id": 25, "chat": {"id": 42, "type": "private"}, **extra})

    async def test_extra_actions_and_explicit_or_inherited_telegram_topic(self):
        for action in ("upload_document", "find_location", "record_video_note", "upload_video_note"):
            self.assertIs(await self.telegram.send_chat_action(42, action, message_thread_id=7), True)
        inbound = self.message(self.telegram, message_thread_id=9)
        self.assertIs(await inbound.typing(), True)
        self.assertIs(await inbound.send_chat_action("upload_document"), True)
        self.assertIs(await self.message(self.telegram).typing(), True)
        self.assertEqual(self.posts, [
            ("api.telegram.org", {"chat_id": 42, "action": action, "message_thread_id": 7})
            for action in ("upload_document", "find_location", "record_video_note", "upload_video_note")
        ] + [
            ("api.telegram.org", {"chat_id": 42, "action": "typing", "message_thread_id": 9}),
            ("api.telegram.org", {"chat_id": 42, "action": "upload_document", "message_thread_id": 9}),
            ("api.telegram.org", {"chat_id": 42, "action": "typing"}),
        ])

    async def test_invalid_thread_and_bale_actions_fail_before_io(self):
        class IntSubtype(int):
            pass

        for value in (True, False, "7", 7.0, IntSubtype(7), 0, -1):
            with self.subTest(value=value):
                error = ValueError if type(value) is int else TypeError
                with self.assertRaises(error):
                    await self.telegram.send_chat_action(42, "typing", message_thread_id=value)
                with self.assertRaises(error):
                    await self.message(self.telegram, message_thread_id=value).typing()
        for action in ("upload_document", "find_location", "record_video_note", "upload_video_note"):
            with self.subTest(action=action):
                with self.assertRaises(ValueError):
                    await self.bale.send_chat_action(42, action)
                with self.assertRaises(ValueError):
                    await self.message(self.bale).send_chat_action(action)
        with self.assertRaisesRegex(ValueError, "topic"):
            await self.bale.send_chat_action(42, "typing", message_thread_id=7)
        with self.assertRaisesRegex(ValueError, "topic"):
            await self.message(self.bale, message_thread_id=7).typing()
        self.assertEqual(self.posts, [])

    async def test_bale_unchanged_raw_call_and_legacy_positional_adapter(self):
        self.assertIs(await self.bale.send_chat_action(42, "typing"), True)
        self.assertIs(await self.telegram.call("sendChatAction", chat_id=42,
                                              action="futureAction", message_thread_id=11), True)
        self.assertEqual(self.posts, [
            ("tapi.bale.ai", {"chat_id": 42, "action": "typing"}),
            ("api.telegram.org", {"chat_id": 42, "action": "futureAction", "message_thread_id": 11}),
        ])

        class LegacyAdapter(bt.Bot):
            def __init__(self):
                self.calls = []

            async def send_chat_action(self, chat_id, action):
                self.calls.append((chat_id, action))
                return True

        adapter = LegacyAdapter()
        self.assertIs(await self.message(adapter).typing(), True)
        self.assertEqual(adapter.calls, [(42, "typing")])
