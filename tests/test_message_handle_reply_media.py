import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import httpx
import batoon as bt


class MessageHandleReplyMediaTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.result = {"message_id": 11, "chat": {"id": -42}, "message_thread_id": 3}
        def respond(request):
            self.calls.append((request.url.path.rsplit("/", 1)[-1], request.headers.get("content-type"), request.content))
            return httpx.Response(200, json={"ok": True, "result": self.result})
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic-handle-media", http_client=self.http)

    async def test_native_three_lanes_and_fixed_reply_topic(self):
        handle = bt.MessageHandle(self.bot, chat_id=-42, message_id=8, thread_id=3)
        markup = bt.InlineKeyboard(bt.InlineRow(bt.InlineButton.disabled("wait")))
        cases = (("photo", "PHOTO-ID", "sendPhoto"), ("video", "VIDEO-ID", "sendVideo"),
                 ("document", "https://example.invalid/file.pdf", "sendDocument"))
        for index, (kind, media, method) in enumerate(cases):
            sent = await handle.reply_media(kind, media, caption="sample", reply_markup=markup)
            self.assertEqual((sent.chat_id, sent.message_id), (-42, 11))
            call_method, _, body = self.calls[index]
            self.assertEqual(call_method, method)
            self.assertEqual(json.loads(body), {"chat_id": -42, kind: media, "reply_to_message_id": 8,
                                                "message_thread_id": 3, "caption": "sample",
                                                "reply_markup": markup.to_dict()})
        self.result = {"message_id": 11, "chat": {"id": -42}}
        await bt.MessageHandle(self.bot, chat_id=-42, message_id=8).reply_media("photo", "PHOTO-ID")
        self.assertEqual(json.loads(self.calls[-1][2]), {"chat_id": -42, "photo": "PHOTO-ID", "reply_to_message_id": 8})

    async def test_explicit_local_path_multipart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"sample.pdf"
            path.write_bytes(b"synthetic-pdf")
            handle = bt.MessageHandle(self.bot, chat_id=-42, message_id=8, thread_id=3)
            self.assertEqual(self.calls, [])
            await handle.reply_media("document", path)
            method, content_type, body = self.calls[0]
            self.assertEqual(method, "sendDocument")
            self.assertIn("multipart/form-data", content_type)
            for value in (b'name="reply_to_message_id"', b'name="message_thread_id"',
                          b'name="document"', b'filename="sample.pdf"', b'synthetic-pdf'):
                self.assertIn(value, body)
            self.assertEqual(len(self.calls), 1)

    async def test_invalid_args_and_native_or_adapter_receipt_no_retry(self):
        handle = bt.MessageHandle(self.bot, chat_id=-42, message_id=8, thread_id=3)
        for args, kwargs in (
            (("sticker", "id"), {}), ((True, "id"), {}), (("photo", None), {}),
            (("photo", "attach://PRIVATE"), {}), (("photo", "id"), {"caption": "PRIVATE\ud800"}),
            (("photo", "id"), {"reply_markup": []}), (("photo", "id"), {"chat_id": -99}),
            (("photo", "id"), {"reply_to_message_id": 99}),
        ):
            with self.assertRaises((ValueError, TypeError)) as caught:
                await handle.reply_media(*args, **kwargs)
            self.assertNotIn("PRIVATE", str(caught.exception))
        self.assertEqual(self.calls, [])
        self.result = {"message_id": 11, "chat": {"id": -42}, "message_thread_id": 4}
        with self.assertRaises(bt.ResponseError):
            await handle.reply_media("photo", "id")
        self.assertEqual(len(self.calls), 1)
        valid = bt.Message.from_dict(self.bot, {"message_id": 11, "chat": {"id": -42}})
        bad = replace(valid, raw={"message_id": 99})
        with patch.object(self.bot, "send_document", return_value=bad) as send:
            with self.assertRaises(bt.ResponseError):
                await handle.reply_media("document", "id")
            send.assert_awaited_once_with(-42, "id", reply_to_message_id=8, message_thread_id=3)
        self.assertEqual(len(self.calls), 1)

    async def test_saved_string_reference_rejected_before_custom_delegate(self):
        handle = bt.MessageHandle(self.bot, chat_id=-42, message_id=8)
        valid = bt.Message.from_dict(self.bot, {"message_id": 11, "chat": {"id": -42}})
        for kind in ("photo", "video", "document"):
            with patch.object(self.bot, "send_" + kind, return_value=valid) as send:
                for media in ("", " ", "attach://PRIVATE", "invalid\ud800"):
                    with self.assertRaises(ValueError) as caught:
                        await handle.reply_media(kind, media)
                    self.assertNotIn("PRIVATE", str(caught.exception))
                send.assert_not_awaited()
                for media in ("FILE-ID", "https://example.invalid/a"):
                    self.assertIs(await handle.reply_media(kind, media), valid)
                    send.assert_awaited_with(-42, media, reply_to_message_id=8)
        self.assertEqual(self.calls, [])

    async def test_custom_string_subclass_does_not_get_extra_validation_hook(self):
        class Reference(str):
            def strip(self):
                raise AssertionError("custom hook must not run twice")
        media = Reference("FILE-ID")
        handle = bt.MessageHandle(self.bot, chat_id=-42, message_id=8)
        valid = bt.Message.from_dict(self.bot, {"message_id": 11, "chat": {"id": -42}})
        with patch.object(self.bot, "send_photo", return_value=valid) as send:
            self.assertIs(await handle.reply_media("photo", media), valid)
            self.assertIs(send.await_args.args[1], media)
        self.assertEqual(self.calls, [])
