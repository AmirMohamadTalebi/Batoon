"""Offline one-shot status indicators for saved messages, both providers."""
import json
import unittest
from unittest.mock import patch

import httpx

import batoon as bt
from test_offline_network import block_external_network


BALE_ACTIONS = ("typing", "upload_photo", "record_video", "upload_video",
                "record_voice", "upload_voice", "choose_sticker")
TELEGRAM_EXTRA = ("upload_document", "find_location", "record_video_note", "upload_video_note")


class MessageHandleChatActionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.result = True
        self.status = 200

        def serve(request):
            self.calls.append((request.url.host, request.url.path.rsplit("/", 1)[-1],
                               json.loads(request.content)))
            if self.status != 200:
                return httpx.Response(self.status, json={
                    "ok": False, "description": "SYNTHETIC-PRIVATE",
                    "parameters": {"retry_after": 7}})
            return httpx.Response(200, json={"ok": True, "result": self.result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False, follow_redirects=True)
        self.addAsyncCleanup(self.http.aclose)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)
        self.telegram = bt.Bot("TG_SYNTHETIC", platform="telegram", http_client=self.http)

    async def test_native_common_actions_and_typing_are_single_explicit_chat_calls(self):
        for bot, host in ((self.bale, "tapi.bale.ai"), (self.telegram, "api.telegram.org")):
            handle = bt.MessageHandle(bot, chat_id=42, message_id=91)
            before = len(self.calls)
            for action in BALE_ACTIONS:
                self.assertIs(await handle.send_chat_action(action), True)
            self.assertIs(await handle.typing(), True)
            self.assertEqual(self.calls[before:], [
                (host, "sendChatAction", {"chat_id": 42, "action": action})
                for action in (*BALE_ACTIONS, "typing")
            ])
            self.assertEqual((handle.chat_id, handle.message_id, handle.thread_id), (42, 91, None))

    async def test_saved_telegram_topic_explicit_only_and_extra_actions(self):
        handle = bt.MessageHandle(self.telegram, chat_id=-42, message_id=9, thread_id=7)
        for action in (*BALE_ACTIONS, *TELEGRAM_EXTRA):
            self.assertIs(await handle.send_chat_action(action), True)
        self.assertIs(await handle.typing(), True)
        self.assertEqual(self.calls, [
            ("api.telegram.org", "sendChatAction", {"chat_id": -42, "action": action, "message_thread_id": 7})
            for action in (*BALE_ACTIONS, *TELEGRAM_EXTRA, "typing")
        ])

    async def test_bale_topic_extra_action_and_unknown_values_rejected_before_any_request(self):
        b = bt.MessageHandle(self.bale, chat_id=42, message_id=91)
        t = bt.MessageHandle(self.telegram, chat_id=42, message_id=91)
        b_topic = bt.MessageHandle(self.bale, chat_id=42, message_id=91, thread_id=7)
        for action in TELEGRAM_EXTRA:
            with self.assertRaises(ValueError):
                await b.send_chat_action(action)
        for handle in (b, t, b_topic):
            for action in (None, True, 7, [], object()):
                with self.assertRaises(TypeError):
                    await handle.send_chat_action(action)
            for action in ("", "future", "TYPING", "secret\ud800"):
                with self.assertRaises(ValueError) as caught:
                    await handle.send_chat_action(action)
                self.assertNotIn("secret", str(caught.exception))
            for override in ({"chat_id": 99}, {"message_id": 7}, {"message_thread_id": 88}):
                with self.assertRaises(TypeError):
                    await handle.send_chat_action("typing", **override)
        with self.assertRaisesRegex(ValueError, "topic"):
            await b_topic.typing()
        self.assertEqual(self.calls, [])

    async def test_native_result_and_failure_preserved_without_replay(self):
        for bot in (self.bale, self.telegram):
            handle = bt.MessageHandle(bot, chat_id=42, message_id=91)
            self.status, self.result = 200, False
            before = len(self.calls)
            self.assertIs(await handle.typing(), False)
            for bad in (None, 0, 1, [], {}):
                self.result = bad
                with self.assertRaises(bt.ResponseError):
                    await handle.typing()
            self.status = 429
            with self.assertRaises(bt.APIError) as caught:
                await handle.typing()
            self.assertEqual(caught.exception.retry_after, 7)
            self.assertNotIn("SYNTHETIC-PRIVATE", str(caught.exception))
            self.assertEqual(len(self.calls) - before, 7)

    async def test_legacy_positional_adapter_and_telegram_topic_signature(self):
        class LegacyBot(bt.Bot):
            def __init__(self):
                self.action_calls = []

            async def send_chat_action(self, chat_id, action):
                self.action_calls.append((chat_id, action))
                return True

        adapter = LegacyBot()
        bound = bt.MessageHandle(adapter, chat_id=42, message_id=99)
        self.assertTrue(await bound.typing())
        self.assertTrue(await bound.send_chat_action("upload_photo"))
        self.assertEqual(adapter.action_calls, [(42, "typing"), (42, "upload_photo")])

        handle = bt.MessageHandle(self.telegram, chat_id=42, message_id=9, thread_id=7)
        primary = RuntimeError("synthetic primary")
        with patch.object(self.telegram, "send_chat_action", side_effect=primary) as send:
            with self.assertRaises(RuntimeError) as caught:
                await handle.typing()
            self.assertIs(caught.exception, primary)
            send.assert_awaited_once_with(42, "typing", message_thread_id=7)
        self.assertEqual(self.calls, [])

    async def test_address_restoration_before_deferred_reply_never_retargets(self):
        for bot, host, topic in ((self.bale, "tapi.bale.ai", None),
                                 (self.telegram, "api.telegram.org", 7)):
            incoming = {"message_id": 9, "chat": {"id": 42, "type": "private"}}
            if topic is not None:
                incoming["message_thread_id"] = topic
            handle = bt.MessageHandle.from_message(bt.Message.from_dict(bot, incoming))
            before = len(self.calls)
            self.assertTrue(await handle.send_chat_action("upload_photo"))
            self.assertEqual(self.calls[before:], [(host, "sendChatAction", {
                "chat_id": 42, "action": "upload_photo",
                **({"message_thread_id": topic} if topic is not None else {})
            })])
