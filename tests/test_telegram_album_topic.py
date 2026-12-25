"""Deferred offline regressions for Telegram topic-bound photo/video albums."""
import json
import unittest
from collections.abc import Sequence
from pathlib import Path
from unittest.mock import patch

import batoon as bt
import httpx
from test_offline_network import block_external_network


class TelegramAlbumTopicTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.posts = []
        self.override = {}
        self.albums = [bt.AlbumPhoto("synthetic-photo"), bt.AlbumVideo("synthetic-video")]

        def fake_api(request):
            body = json.loads(request.content)
            self.posts.append((request.url.host, body))
            result = []
            for index in range(len(body["media"])):
                member = {"message_id": 25 + index, "chat": {"id": 42, "type": "private"}}
                if "message_thread_id" in body:
                    member["message_thread_id"] = body["message_thread_id"]
                if index == 1:
                    member.update(self.override)
                result.append(member)
            return httpx.Response(200, json={"ok": True, "result": result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=http)

    @staticmethod
    def message(bot, **fields):
        return bt.Message.from_dict(bot, {"message_id": 12, "chat": {"id": 42, "type": "private"}, **fields})

    async def test_native_explicit_bound_and_restored_saved_topics(self):
        sent = await self.telegram.send_media_group(42, self.albums, message_thread_id=9)
        self.assertEqual([item.message_thread_id for item in sent], [9, 9])
        message = self.message(self.telegram, is_topic_message=True, message_thread_id=7)
        handle = bt.MessageHandle.from_message(message)
        handle = bt.MessageHandle.from_dict(self.telegram, handle.to_dict())
        for method in (message.answer_media_group, message.reply_media_group, handle.reply_media_group):
            sent = await method(self.albums)
            self.assertEqual([item.message_id for item in sent], [25, 26])
            self.assertEqual([item.message_thread_id for item in sent], [7, 7])
            body = self.posts[-1][1]
            self.assertEqual(body["message_thread_id"], 7)
            if method.__name__.startswith("reply"):
                self.assertEqual(body["reply_parameters"], {"message_id": 12})
            else:
                self.assertNotIn("reply_parameters", body)

    async def test_invalid_topic_or_count_preflight_before_file_access_or_io(self):
        inaccessible = [bt.AlbumPhoto(Path("/nonexistent-synthetic-photo")),
                        bt.AlbumVideo(Path("/nonexistent-synthetic-video"))]
        for invalid in (False, "1", 1.0, -1, 0):
            with self.assertRaises((TypeError, ValueError)):
                await self.telegram.send_media_group(42, inaccessible, message_thread_id=invalid)
        with self.assertRaisesRegex(TypeError, "only on Telegram"):
            await self.bale.send_media_group(42, inaccessible, message_thread_id=7)
        for fields in ({"is_topic_message": True}, {"is_topic_message": False},
                       {"message_thread_id": True}, {"message_thread_id": 0},
                       {"direct_messages_topic": {"topic_id": 7}}):
            message = self.message(self.telegram, **fields)
            for method in (message.answer_media_group, message.reply_media_group):
                with self.assertRaises((TypeError, ValueError)):
                    await method(inaccessible)
        handle = bt.MessageHandle(self.telegram, chat_id=42, message_id=12, thread_id=7)
        for items in (inaccessible[:1], inaccessible * 6):
            with self.assertRaisesRegex(ValueError, "2 to 10"):
                await handle.reply_media_group(items)

        class LyingSequence(Sequence):
            def __len__(self):
                return 2

            def __getitem__(self, index):
                return bt.AlbumPhoto("synthetic")

        with self.assertRaisesRegex(ValueError, "does not match"):
            await handle.reply_media_group(LyingSequence())
        self.assertEqual(self.posts, [])

    async def test_each_receipt_topic_context_and_duplicate_checked_without_retry(self):
        message = self.message(self.telegram, message_thread_id=7)
        handle = bt.MessageHandle.from_message(message)
        for override in ({"message_thread_id": 8}, {"message_thread_id": True},
                         {"message_id": 25}, {"business_connection_id": "special"}):
            self.override = override
            for method in (message.answer_media_group, message.reply_media_group, handle.reply_media_group):
                with self.assertRaises(bt.ResponseError):
                    await method(self.albums)
        self.assertEqual(len(self.posts), 12)

    async def test_default_bale_and_adapter_contract_preserved(self):
        message = self.message(self.bale, message_thread_id=7)
        for method in (message.answer_media_group, message.reply_media_group,
                       bt.MessageHandle.from_message(message).reply_media_group):
            with self.assertRaisesRegex(ValueError, "topic"):
                await method(self.albums)
        self.assertEqual(self.posts, [])
        await self.bale.send_media_group(42, self.albums[:1])
        self.assertNotIn("message_thread_id", self.posts[-1][1])
        ordinary = self.message(self.telegram)
        handle = bt.MessageHandle.from_message(ordinary)
        for method in (ordinary.answer_media_group, ordinary.reply_media_group, handle.reply_media_group):
            await method(self.albums)
            self.assertNotIn("message_thread_id", self.posts[-1][1])
        receipts = [self.message(self.telegram, message_id=i) for i in (25, 26)]
        with patch.object(self.telegram, "send_media_group", return_value=receipts) as send:
            await handle.reply_media_group(self.albums)
            send.assert_awaited_once_with(42, tuple(self.albums), reply_to_message_id=12)
        await self.telegram.call("sendMediaGroup", chat_id=42, media=[{"type": "photo", "media": "id"}],
                                 message_thread_id=0)
        self.assertEqual(self.posts[-1][1]["message_thread_id"], 0)
