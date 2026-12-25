"""Deferred offline regressions for Telegram sticker replies and explicit topics."""
import json
import tempfile
import unittest
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import AsyncMock

import batoon as bt
import httpx
from test_offline_network import block_external_network


class TelegramStickerSendTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.posts = []
        self.override = {}

        def fake_api(request):
            content_type = request.headers["content-type"]
            if content_type.startswith("multipart/form-data;"):
                parts = BytesParser(policy=policy.default).parsebytes(
                    f"Content-Type: {content_type}\r\n\r\n".encode() + request.content
                )
                body = {part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
                        for part in parts.iter_parts()}
                body["chat_id"] = int(body["chat_id"])
                for key in ("reply_parameters", "reply_markup"):
                    if key in body:
                        body[key] = json.loads(body[key])
                if "message_thread_id" in body:
                    body["message_thread_id"] = int(body["message_thread_id"])
            else:
                body = json.loads(request.content)
            self.posts.append((request.url.host, body))
            result = {"message_id": 25, "chat": {"id": 42, "type": "private"}}
            if "message_thread_id" in body:
                result["message_thread_id"] = body["message_thread_id"]
            result.update(self.override)
            return httpx.Response(200, json={"ok": True, "result": result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=http)

    @staticmethod
    def message(bot, **fields):
        return bt.Message.from_dict(bot, {"message_id": 12, "chat": {"id": 42, "type": "private"}, **fields})

    async def test_native_bound_topic_reply_markup_and_multipart(self):
        keyboard = bt.InlineKeyboard().row(bt.InlineButton.callback("Fixture", "choose"))
        await self.telegram.send_sticker(42, "fixture", message_thread_id=9,
                                         reply_to_message_id=12, reply_markup=keyboard)
        native = {"chat_id": 42, "sticker": "fixture", "message_thread_id": 9,
                  "reply_parameters": {"message_id": 12}, "reply_markup": keyboard.to_dict()}
        self.assertEqual(self.posts[-1][1], native)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.webp"
            path.write_bytes(b"synthetic upload")
            await self.telegram.send_sticker(42, path, message_thread_id=9,
                                             reply_to_message_id=12, reply_markup=keyboard)
            self.assertEqual(self.posts[-1][1], {**native, "sticker": b"synthetic upload"})
        message = self.message(self.telegram, is_topic_message=True, message_thread_id=7)
        await message.answer_sticker("fixture", reply_markup=keyboard)
        self.assertEqual(self.posts[-1][1], {key: value for key, value in {
            **native, "message_thread_id": 7,
        }.items() if key != "reply_parameters"})
        await message.reply_sticker("fixture", reply_markup=keyboard)
        self.assertEqual(self.posts[-1][1], {**native, "message_thread_id": 7})

    async def test_invalid_inputs_and_unsupported_bale_before_io(self):
        for field in ("message_thread_id", "reply_to_message_id"):
            for bad in (True, "9", 0, -1, 1.0):
                with self.assertRaises((TypeError, ValueError)):
                    await self.telegram.send_sticker(42, Path("/never-open"), **{field: bad})
        with self.assertRaisesRegex(TypeError, "reply_markup"):
            await self.telegram.send_sticker(42, Path("/never-open"), reply_markup=True)
        for option in ({"message_thread_id": 9}, {"reply_to_message_id": 12},
                       {"reply_markup": bt.InlineKeyboard()}):
            with self.assertRaisesRegex(TypeError, "only on Telegram"):
                await self.bale.send_sticker(42, Path("/never-open"), **option)
        with self.assertRaisesRegex(ValueError, "only on Telegram"):
            await self.message(self.bale).reply_sticker("fixture")
        with self.assertRaisesRegex(ValueError, "topic"):
            await self.message(self.bale, message_thread_id=7).answer_sticker("fixture")
        for fields in ({"is_topic_message": True}, {"is_topic_message": False},
                       {"message_thread_id": 0}, {"direct_messages_topic": {"topic_id": 7}}):
            message = self.message(self.telegram, **fields)
            for method in (message.answer_sticker, message.reply_sticker):
                with self.assertRaises((ValueError, TypeError)):
                    await method(Path("/never-open"))
        self.assertEqual(self.posts, [])

    async def test_receipt_mismatch_no_retry_and_default_adapters_unchanged(self):
        message = self.message(self.telegram, message_thread_id=7)
        for fields in ({"message_thread_id": 8}, {"business_connection_id": "special"}):
            self.override = fields
            for method in (message.answer_sticker, message.reply_sticker):
                with self.assertRaises(bt.ResponseError):
                    await method("fixture")
        self.assertEqual(len(self.posts), 4)
        self.override = {}
        await self.bale.send_sticker(42, "fixture")
        self.assertEqual(self.posts[-1][1], {"chat_id": 42, "sticker": "fixture"})
        await self.message(self.telegram).reply_sticker("fixture")
        self.assertEqual(self.posts[-1][1], {"chat_id": 42, "sticker": "fixture",
                                             "reply_parameters": {"message_id": 12}})
        adapter = AsyncMock(spec=bt.Bot)
        await self.message(adapter).answer_sticker("fixture")
        adapter.send_sticker.assert_awaited_once_with(42, "fixture")
        await self.telegram.call("sendSticker", chat_id=42, sticker="fixture", reply_to_message_id=12)
        self.assertEqual(self.posts[-1][1]["reply_to_message_id"], 12)
