"""Offline regression coverage for inherited HTTPX upload content types."""

from email import policy
from email.parser import BytesParser
import json
from pathlib import Path
import tempfile
import unittest

import httpx

import batoon as bt


class MultipartClientDefaultsTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_document_and_album_replace_only_upload_content_type(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            document = root / "guide.pdf"
            photo = root / "sample.jpg"
            document.write_bytes(b"synthetic document")
            photo.write_bytes(b"synthetic photo")

            for default_type in ("application/json", "multipart/form-data"):
                with self.subTest(content_type=default_type):
                    calls = []
                    boundaries = []
                    message = {"message_id": 19, "chat": {"id": 42}}

                    async def handle(request):
                        method = request.url.path.rsplit("/", 1)[-1]
                        calls.append(method)
                        content_type = request.headers["content-type"]
                        self.assertEqual(request.headers["x-project"], "test")
                        body = await request.aread()
                        if method == "sendMessage":
                            self.assertEqual(content_type, default_type)
                            self.assertEqual(json.loads(body), {"chat_id": 42, "text": "Hello"})
                            return httpx.Response(200, json={"ok": True, "result": message})

                        parsed = BytesParser(policy=policy.default).parsebytes(
                            f"Content-Type: {content_type}\r\n\r\n".encode("ascii") + body
                        )
                        self.assertEqual(parsed.get_content_type(), "multipart/form-data")
                        self.assertTrue(parsed.is_multipart())
                        boundary = parsed.get_boundary()
                        self.assertRegex(boundary, r"^[0-9a-f]{32}$")
                        boundaries.append(boundary)
                        parts = {
                            part.get_param("name", header="content-disposition"): part
                            for part in parsed.iter_parts()
                        }
                        self.assertEqual(parts["chat_id"].get_payload(decode=True), b"42")
                        if method == "sendDocument":
                            self.assertEqual(parts["document"].get_filename(), document.name)
                            self.assertEqual(
                                parts["document"].get_payload(decode=True), b"synthetic document"
                            )
                            return httpx.Response(200, json={"ok": True, "result": message})

                        self.assertEqual(method, "sendMediaGroup")
                        self.assertEqual(json.loads(parts["media"].get_payload(decode=True)), [
                            {"type": "photo", "media": "attach://media_0"}
                        ])
                        self.assertEqual(parts["media_0"].get_filename(), photo.name)
                        self.assertEqual(parts["media_0"].get_payload(decode=True), b"synthetic photo")
                        return httpx.Response(200, json={"ok": True, "result": [message]})

                    async with httpx.AsyncClient(
                        headers={"Content-Type": default_type, "X-Project": "test"},
                        transport=httpx.MockTransport(handle),
                        trust_env=False,
                    ) as http:
                        bot = bt.Bot("synthetic-token", http_client=http)
                        await bot.send_document(42, document)
                        await bot.send_media_group(42, [bt.AlbumPhoto(photo)])
                        await bot.send_message(42, "Hello")
                        self.assertEqual(http.headers["content-type"], default_type)
                    self.assertEqual(calls, ["sendDocument", "sendMediaGroup", "sendMessage"])
                    self.assertEqual(len(set(boundaries)), 2)
