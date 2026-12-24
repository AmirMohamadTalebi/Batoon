"""Offline wire checks for bound media replies and unquoted sends."""

import json
from pathlib import Path
import unittest
from unittest.mock import patch

import httpx

import batoon as bt
from test_offline_network import block_external_network


MEDIA = {
    "photo": "sendPhoto", "video": "sendVideo", "document": "sendDocument",
    "audio": "sendAudio", "voice": "sendVoice", "animation": "sendAnimation",
}


class BoundTopicMediaTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.result = {"message_id": 21, "chat": {"id": -42}}

        def transport(request):
            method = request.url.path.rsplit("/", 1)[-1]
            self.calls.append((method, json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": self.result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("SYNTHETIC_MEDIA_ONLY", http_client=http)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot, {"message_id": 9, "chat": {"id": -42}, **fields})

    async def test_each_reply_and_answer_uses_same_topic_with_only_replies_quoted(self):
        message = self.message(message_thread_id=7)
        markup = bt.ReplyKeyboardMarkup().row("نمونه")
        expected = []
        for kind, method in MEDIA.items():
            request = {"chat_id": -42, kind: "file-id", "message_thread_id": 7,
                       "reply_markup": {"keyboard": [["نمونه"]]}}
            options = {"reply_markup": markup}
            if kind != "animation":
                options["caption"] = "توضیح"
                request["caption"] = "توضیح"
            for action in ("answer", "reply"):
                with self.subTest(kind=kind, action=action):
                    sent = await getattr(message, f"{action}_{kind}")("file-id", **options)
                    self.assertIsInstance(sent, bt.Message)
                    self.assertEqual(sent.message_id, 21)
                    body = {**request, "reply_to_message_id": 9} if action == "reply" else request
                    expected.append((method, body))
        self.assertEqual(self.calls, expected)

    async def test_general_chat_does_not_invent_topic_and_legacy_overrides_remain(self):
        await self.message().answer_photo("same-photo")
        await self.message().reply_voice("voice-id")
        await self.message(message_thread_id=7).reply_document(
            "document-id", reply_to_message_id=12, message_thread_id=8, caption="",
        )
        self.assertEqual(self.calls, [
            ("sendPhoto", {"chat_id": -42, "photo": "same-photo"}),
            ("sendVoice", {"chat_id": -42, "voice": "voice-id", "reply_to_message_id": 9}),
            ("sendDocument", {"chat_id": -42, "document": "document-id", "reply_to_message_id": 12,
                              "message_thread_id": 8, "caption": ""}),
        ])

    async def test_invalid_routing_and_options_fail_before_io_even_for_local_upload(self):
        with patch("batoon.client._open_upload_stream", side_effect=AssertionError("Must fail before opening file")):
            for raw_topic in (True, "7", {}):
                message = self.message(message_thread_id=raw_topic)
                for kind in MEDIA:
                    for action in ("reply", "answer"):
                        with self.subTest(kind=kind, action=action, topic=raw_topic):
                            with self.assertRaisesRegex(TypeError, "topic ID"):
                                await getattr(message, f"{action}_{kind}")(Path("synthetic-file"))
            message = self.message(message_thread_id=7)
            with self.assertRaisesRegex(ValueError, "inherited topic"):
                await message.reply_photo(Path("synthetic-file"), message_thread_id=None)
            with self.assertRaisesRegex(TypeError, "reply_to_message_id"):
                await message.reply_photo(Path("synthetic-file"), reply_to_message_id=True)
            with self.assertRaisesRegex(TypeError, "message_thread_id"):
                await message.reply_video(Path("synthetic-file"), message_thread_id="7")
            with self.assertRaisesRegex(TypeError, "caption"):
                await message.answer_voice(Path("synthetic-file"), caption=123)
            with self.assertRaisesRegex(TypeError, "reply_markup"):
                await message.reply_animation(Path("synthetic-file"), reply_markup=[])
            with self.assertRaisesRegex(TypeError, "chat ID"):
                await self.message(chat={"id": False}).answer_document(Path("synthetic-file"))
            with self.assertRaisesRegex(TypeError, "message ID"):
                await self.message(message_id=True).reply_audio(Path("synthetic-file"))
        self.assertEqual(self.calls, [])

    async def test_bound_caption_preflight_keeps_adapter_and_valid_text_contract(self):
        message = self.message(message_thread_id=7)
        sent = bt.Message.from_dict(self.bot, self.result)
        with (patch.object(self.bot, "send_photo", return_value=sent) as send_photo,
              patch.object(self.bot, "send_voice", return_value=sent) as send_voice):
            for operation in (message.answer_photo, message.reply_photo, message.reply_voice):
                with self.subTest(operation=operation.__name__):
                    with self.assertRaisesRegex(ValueError, "caption") as caught:
                        await operation("fixture-id", caption="synthetic-private\ud800")
                    self.assertNotIn("synthetic-private", str(caught.exception))
                    self.assertIsNone(caught.exception.__context__)
            send_photo.assert_not_called()
            send_voice.assert_not_called()

            self.assertIs(await message.answer_photo("fixture-id", caption="  توضیح  "), sent)
            send_photo.assert_awaited_once_with(-42, "fixture-id", caption="  توضیح  ", message_thread_id=7)
            self.assertIs(await message.reply_voice("fixture-id", caption=""), sent)
            send_voice.assert_awaited_once_with(
                -42, "fixture-id", caption="", message_thread_id=7, reply_to_message_id=9,
            )
        self.assertEqual(self.calls, [])

    async def test_bound_text_and_media_reject_chat_override_before_custom_bot(self):
        message = self.message(message_thread_id=7)
        with (patch.object(self.bot, "send_text") as send_text,
              patch.object(self.bot, "send_photo") as send_photo,
              patch.object(self.bot, "send_document") as send_document):
            for method, arg in (
                (message.answer, "نمونه"), (message.reply, "نمونه"),
                (message.reply_photo, "photo-id"), (message.reply_document, "document-id"),
            ):
                with self.subTest(method=method.__name__):
                    with self.assertRaisesRegex(TypeError, "cannot override chat_id"):
                        await method(arg, chat_id=777)
            send_text.assert_not_called()
            send_photo.assert_not_called()
            send_document.assert_not_called()
        self.assertEqual(self.calls, [])

    async def test_invalid_response_raises_without_retry_or_delivery_to_another_topic(self):
        self.result = {"message_id": True}
        with self.assertRaisesRegex(bt.ResponseError, "sendAnimation"):
            await self.message(message_thread_id=7).answer_animation("animation-id")
        self.assertEqual(self.calls, [
            ("sendAnimation", {"chat_id": -42, "animation": "animation-id", "message_thread_id": 7}),
        ])
