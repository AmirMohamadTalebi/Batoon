"""Deferred offline coverage of typed Telegram reply translation for media/contact/location."""
from email.parser import BytesParser
from email.policy import default
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx

import batoon as bt


class TelegramMediaReplyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []

        async def fake_api(request):
            self.assertEqual(request.method, "POST")
            method = request.url.path.rsplit("/", 1)[-1]
            content = await request.aread()
            if request.headers["Content-Type"].startswith("multipart/form-data;"):
                message = BytesParser(policy=default).parsebytes(
                    f"Content-Type: {request.headers['Content-Type']}\r\n\r\n".encode() + content
                )
                body = {part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
                        for part in message.iter_parts()}
                body["reply_parameters"] = json.loads(body["reply_parameters"])
            else:
                body = json.loads(content)
            self.posts.append((request.url.host, method, body))
            result = {"message_id": 25, "chat": {"id": 42, "type": "private"}}
            if method == "sendMediaGroup":
                result = [result, {**result, "message_id": 26}]
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=self.http, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)

    async def test_supported_typed_media_contact_and_location(self):
        bot = self.telegram
        methods = (
            (bot.send_photo, "sendPhoto", (42, "photo-id")),
            (bot.send_video, "sendVideo", (42, "video-id")),
            (bot.send_document, "sendDocument", (42, "document-id")),
            (bot.send_audio, "sendAudio", (42, "audio-id")),
            (bot.send_voice, "sendVoice", (42, "voice-id")),
            (bot.send_animation, "sendAnimation", (42, "animation-id")),
            (bot.send_contact, "sendContact", (42, "+001", "Name")),
            (bot.send_location, "sendLocation", (42, 10.1, 21.2)),
        )
        for operation, method, args in methods:
            with self.subTest(method=method):
                sent = await operation(*args, reply_to_message_id=12)
                self.assertEqual(sent.message_id, 25)
                host, actual, body = self.posts[-1]
                self.assertEqual((host, actual), ("api.telegram.org", method))
                self.assertEqual(body["reply_parameters"], {"message_id": 12})
                self.assertNotIn("reply_to_message_id", body)
        self.assertEqual(len(self.posts), len(methods))

    async def test_album_and_multipart_media_preserve_files_and_reply(self):
        with TemporaryDirectory() as directory:
            photo = Path(directory) / "photo.jpg"
            photo.write_bytes(b"synthetic-photo")
            await self.telegram.send_photo(42, photo, reply_to_message_id=12,
                                           allow_sending_without_reply=False)
            await self.telegram.send_media_group(
                42, [bt.AlbumPhoto(photo), bt.AlbumVideo("video-id")], reply_to_message_id=12,
            )
        _, method, body = self.posts[0]
        self.assertEqual(method, "sendPhoto")
        self.assertEqual(body["photo"], b"synthetic-photo")
        self.assertEqual(body["reply_parameters"], {"message_id": 12, "allow_sending_without_reply": False})
        self.assertNotIn("reply_to_message_id", body)
        _, method, body = self.posts[1]
        self.assertEqual(method, "sendMediaGroup")
        self.assertEqual(body["media_0"], b"synthetic-photo")
        self.assertEqual(body["reply_parameters"], {"message_id": 12})
        self.assertNotIn("reply_to_message_id", body)
        self.assertEqual(json.loads(body["media"]), [
            {"type": "photo", "media": "attach://media_0"}, {"type": "video", "media": "video-id"},
        ])

    async def test_bad_reply_options_fail_before_file_open_or_request(self):
        with patch("batoon.client._open_upload_file", side_effect=AssertionError("unexpected file access")), \
             patch("batoon.client._prepare_album", side_effect=AssertionError("unexpected album access")):
            for kwargs in (
                {"reply_parameters": {"message_id": 13}, "reply_to_message_id": 12},
                {"reply_to_message_id": True},
                {"allow_sending_without_reply": True, "reply_to_message_id": None},
            ):
                with self.subTest(kwargs=kwargs), self.assertRaises((TypeError, ValueError)):
                    await self.telegram.send_photo(42, Path("never-open.jpg"), **kwargs)
            with self.assertRaises(TypeError):
                await self.telegram.send_media_group(42, [bt.AlbumPhoto(Path("never-open.jpg"))],
                                                     reply_to_message_id=True)
        self.assertEqual(self.posts, [])

    async def test_bale_unchanged_telegram_none_and_raw_unchanged(self):
        await self.bale.send_photo(42, "photo-id", reply_to_message_id=12)
        await self.bale.send_location(42, 10.1, 21.2, reply_to_message_id=12)
        await self.bale.send_media_group(42, [bt.AlbumPhoto("a"), bt.AlbumVideo("b")], reply_to_message_id=12)
        await self.telegram.send_photo(42, "photo-id", reply_to_message_id=None)
        await self.telegram.call("sendPhoto", chat_id=42, photo="photo-id", reply_to_message_id=12)
        for host, _, body in self.posts[:3]:
            self.assertEqual(host, "tapi.bale.ai")
            self.assertEqual(body["reply_to_message_id"], 12)
            self.assertNotIn("reply_parameters", body)
        self.assertEqual(self.posts[3][2], {"chat_id": 42, "photo": "photo-id"})
        self.assertEqual(self.posts[4][2], {"chat_id": 42, "photo": "photo-id", "reply_to_message_id": 12})
