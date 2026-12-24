import json
import unittest
from dataclasses import replace
from unittest.mock import patch

import httpx
import batoon as bt


class MessageHandleReplyAlbumTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.result = None

        def respond(request):
            body = json.loads(request.content)
            self.calls.append((request.url.path.rsplit("/", 1)[-1], body))
            result = self.result if self.result is not None else [
                {"message_id": 90 - i, "chat": {"id": -42}} for i in range(len(body["media"]))
            ]
            return httpx.Response(200, json={"ok": True, "result": result})
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic-handle-album", http_client=self.http)

    async def test_native_album_reply_address_and_return_order(self):
        handle = bt.MessageHandle(self.bot, chat_id=-42, message_id=8)
        items = [bt.AlbumPhoto("photo-id", caption="sample"), bt.AlbumVideo("https://example.invalid/v.mp4")]
        sent = await handle.reply_media_group(items)
        self.assertEqual([item.message_id for item in sent], [90, 89])
        self.assertEqual(self.calls[0], ("sendMediaGroup", {
            "chat_id": -42, "reply_to_message_id": 8,
            "media": [{"type": "photo", "media": "photo-id", "caption": "sample"},
                      {"type": "video", "media": "https://example.invalid/v.mp4"}],
        }))
        for count in (1, 11):
            self.assertEqual(len(await handle.reply_media_group([bt.AlbumPhoto("id")]*count)), count)
        self.assertEqual(len(self.calls), 3)

    async def test_known_topic_rejected_before_inspection_and_invalid_inputs(self):
        class UnexpectedSequence(list):
            def __iter__(self):
                raise AssertionError("must not inspect known topic")
        handle = bt.MessageHandle(self.bot, chat_id=-42, message_id=8, thread_id=3)
        with self.assertRaises(ValueError):
            await handle.reply_media_group(UnexpectedSequence())
        with self.assertRaises(ValueError):
            await bt.MessageHandle(self.bot, chat_id=-42, message_id=8, thread_id=0).reply_media_group([])
        handle = bt.MessageHandle(self.bot, chat_id=-42, message_id=8)
        for invalid in ("id", None, [], [object()], [bt.AlbumPhoto("attach://PRIVATE")]):
            with self.assertRaises((ValueError, TypeError)) as caught:
                await handle.reply_media_group(invalid)
            self.assertNotIn("PRIVATE", str(caught.exception))
        self.assertEqual(self.calls, [])

    async def test_native_and_adapter_receipt_errors_do_not_retry(self):
        handle = bt.MessageHandle(self.bot, chat_id=-42, message_id=8)
        items = [bt.AlbumPhoto("first"), bt.AlbumVideo("second")]
        for result in ([{"message_id": 1, "chat":{"id": -42}}],
                       [{"message_id": 1, "chat":{"id": -42}}, {"message_id": 1, "chat":{"id": -42}}],
                       [{"message_id": 1, "chat":{"id": -42}}, {"message_id": 2, "chat":{"id": -99}}]):
            self.result = result
            with self.assertRaises(bt.ResponseError):
                await handle.reply_media_group(items)
        self.assertEqual(len(self.calls), 3)
        valid = bt.Message.from_dict(self.bot, {"message_id": 7, "chat": {"id": -42}})
        other = bt.Bot("synthetic-foreign", http_client=self.http)
        foreign = bt.Message.from_dict(other, {"message_id": 8, "chat": {"id": -42}})
        for value in ((valid, valid), [valid], [valid, valid],
                      [valid, foreign], [valid, replace(valid, message_id=8, raw={"message_id": 9})]):
            with patch.object(self.bot, "send_media_group", return_value=value) as send:
                with self.assertRaises(bt.ResponseError):
                    await handle.reply_media_group(items)
                send.assert_awaited_once_with(-42, tuple(items), reply_to_message_id=8)
        self.assertEqual(len(self.calls), 3)
