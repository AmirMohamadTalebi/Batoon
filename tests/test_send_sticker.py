"""Offline tests for the sticker send API."""
import json
import tempfile
import unittest
from email import policy
from email.parser import BytesParser
from pathlib import Path

import httpx

import batoon as bt


class SendStickerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.response = {"ok": True, "result": {"message_id": 19, "chat": {"id": 42}}}

        async def handle(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.method, "POST")
            self.calls.append((
                request.url.path.rsplit("/", 1)[-1],
                request.headers["content-type"],
                await request.aread(),
            ))
            return httpx.Response(200, json=self.response)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        self.addAsyncCleanup(client.aclose)
        self.bot = bt.Bot("synthetic-token", http_client=client)

    async def test_existing_file_id_json_and_typed_result(self):
        sent = await self.bot.send_sticker(42, "STICKER_FILE_ID")
        self.assertIsInstance(sent, bt.Message)
        self.assertEqual(sent.message_id, 19)
        self.assertEqual(sent.chat.id, 42)
        self.assertEqual(len(self.calls), 1)
        method, content_type, body = self.calls[0]
        self.assertEqual((method, content_type), ("sendSticker", "application/json"))
        self.assertEqual(json.loads(body), {"chat_id": 42, "sticker": "STICKER_FILE_ID"})

    async def test_url_sent_as_string_not_downloaded_by_client(self):
        url = "https://example.com/demo.tgs"
        await self.bot.send_sticker("@example", url)
        self.assertEqual(len(self.calls), 1)
        method, content_type, body = self.calls[0]
        self.assertEqual((method, content_type), ("sendSticker", "application/json"))
        self.assertEqual(json.loads(body), {"chat_id": "@example", "sticker": url})

    async def test_local_path_upload_has_exact_parts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "demo.tgs"
            path.write_bytes(b"synthetic sticker")
            await self.bot.send_sticker(42, path)
        self.assertEqual(len(self.calls), 1)
        method, content_type, body = self.calls[0]
        self.assertEqual(method, "sendSticker")
        self.assertTrue(content_type.startswith("multipart/form-data;"))
        parts = BytesParser(policy=policy.default).parsebytes(
            f"Content-Type: {content_type}\r\n\r\n".encode() + body
        )
        self.assertEqual([
            (
                part.get_param("name", header="content-disposition"),
                part.get_filename(), part.get_payload(decode=True),
            )
            for part in parts.iter_parts()
        ], [("chat_id", None, b"42"), ("sticker", "demo.tgs", b"synthetic sticker")])

    async def test_undocumented_fields_rejected_and_keyboard_supported_on_separate_message(self):
        keyboard = bt.ReplyKeyboardMarkup().row("راهنما")
        for name, value in [
            ("reply_markup", keyboard), ("reply_to_message_id", 5),
            ("message_thread_id", 9), ("caption", "متن"),
        ]:
            with self.subTest(name=name), self.assertRaisesRegex(TypeError, name):
                await self.bot.send_sticker(42, "STICKER_FILE_ID", **{name: value})
        self.assertEqual(self.calls, [])
        await self.bot.send_message(42, "راهنما", reply_markup=keyboard)
        self.assertEqual(len(self.calls), 1)
        method, content_type, body = self.calls[0]
        self.assertEqual((method, content_type), ("sendMessage", "application/json"))
        self.assertEqual(json.loads(body), {
            "chat_id": 42, "text": "راهنما", "reply_markup": {"keyboard": [["راهنما"]]},
        })

    async def test_invalid_file_input_fails_before_request(self):
        with self.assertRaises(TypeError):
            await self.bot.send_sticker(42, b"not a Path")
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(FileNotFoundError):
            await self.bot.send_sticker(42, Path(directory) / "missing.tgs")
        self.assertEqual(self.calls, [])

    async def test_unexpected_success_or_api_rejection_are_reported(self):
        self.response = {"ok": True, "result": True}
        with self.assertRaisesRegex(bt.ResponseError, "sendSticker did not return a message"):
            await self.bot.send_sticker(42, "STICKER_FILE_ID")
        self.response = {"ok": False, "error_code": 400, "description": "Synthetic bad request"}
        with self.assertRaises(bt.APIError) as error:
            await self.bot.send_sticker(42, "STICKER_FILE_ID")
        self.assertEqual(error.exception.error_code, 400)
        self.assertEqual(len(self.calls), 2)
