"""Validate send results without direct requests to Bale."""
from email import policy
from email.parser import BytesParser
import json
from pathlib import Path
import tempfile
import unittest

import httpx

import batoon as bt


class SpecialMessage(bt.Message):
    """A subclass supported by Message.reply's Self return contract."""


class MessageResultTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.status = 200
        self.payload = {"ok": True, "result": None}

        async def handle(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.method, "POST")
            self.calls.append((
                request.url.path.rsplit("/", 1)[-1],
                request.headers["content-type"],
                await request.aread(),
            ))
            return httpx.Response(self.status, json=self.payload)

        http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("synthetic-token", http_client=http)
        self.message = SpecialMessage.from_dict(self.bot, {
            "message_id": 17, "chat": {"id": 42}, "message_thread_id": 19,
        }, update_id=21)

    async def test_raw_text_send_preserves_partial_legacy_result_and_all_fields(self):
        partial = {"message_id": 25, "new_field": {"value": "ایران"}}
        for result in (partial, {}):
            self.payload["result"] = result
            self.assertEqual(await self.bot.send_message(42, "سلام", reply_to_message_id=13), result)
        self.assertEqual([(method, json.loads(body)) for method, _, body in self.calls], [
            ("sendMessage", {"chat_id": 42, "text": "سلام", "reply_to_message_id": 13}),
            ("sendMessage", {"chat_id": 42, "text": "سلام", "reply_to_message_id": 13}),
        ])

    async def test_raw_text_send_nonobject_response_is_error_without_retry(self):
        for result in (True, False, None, 42, "private-result", [{"message_id": 1}]):
            with self.subTest(result_type=type(result)):
                self.payload["result"] = result
                before = len(self.calls)
                with self.assertRaisesRegex(bt.ResponseError, "sendMessage did not return a message object") as caught:
                    await self.bot.send_message(42, "سلام")
                self.assertNotIn("private-result", str(caught.exception))
                self.assertEqual(len(self.calls), before + 1)

    async def test_typed_replies_and_direct_media_require_usable_core_ids(self):
        scenarios = (
            ("sendMessage", lambda: self.message.reply("سلام")),
            ("sendPhoto", lambda: self.bot.send_photo(42, "ID")),
            ("sendVideo", lambda: self.bot.send_video(42, "ID")),
            ("sendDocument", lambda: self.bot.send_document(42, "ID")),
            ("sendPhoto", lambda: self.message.reply_photo("ID")),
            ("sendVideo", lambda: self.message.reply_video("ID")),
            ("sendDocument", lambda: self.message.reply_document("ID")),
        )
        malformed = (
            True, None, [], {"message_id": 25}, {"chat": {"id": 42}},
            {"message_id": 25, "chat": {}}, {"message_id": True, "chat": {"id": 42}},
            {"message_id": 25, "chat": {"id": "42"}}, {"message_id": 25, "chat": {"id": False}},
            {"message_id": 25, "chat": 42},
        )
        for method, reply in scenarios:
            for bad in malformed:
                with self.subTest(method=method, result=bad):
                    self.payload["result"] = bad
                    before = len(self.calls)
                    with self.assertRaisesRegex(bt.ResponseError, method):
                        await reply()
                    self.assertEqual(len(self.calls), before + 1)
                    self.assertEqual(self.calls[-1][0], method)

    async def test_valid_text_reply_keeps_subclass_raw_fields_and_existing_defaults(self):
        result = {
            "message_id": 25, "chat": {"id": 42, "type": "private"}, "text": "سلام",
            "unknown_wire_field": {"entries": [1, None]},
        }
        self.payload["result"] = result
        sent = await self.message.reply("سلام")
        self.assertIs(type(sent), SpecialMessage)
        self.assertIsNone(sent.update_id)
        self.assertEqual(sent.raw, result)
        self.assertEqual((sent.message_id, sent.chat.id, sent.text), (25, 42, "سلام"))
        self.assertEqual(json.loads(self.calls[-1][2]), {
            "chat_id": 42, "text": "سلام", "reply_to_message_id": 17, "message_thread_id": 19,
        })
        await self.message.reply("سلام", reply_to_message_id=12, message_thread_id=9)
        self.assertEqual(json.loads(self.calls[-1][2]), {
            "chat_id": 42, "text": "سلام", "reply_to_message_id": 12, "message_thread_id": 9,
        })

    async def test_valid_typed_media_keeps_optional_wire_fields_and_needs_no_from_chat_id(self):
        result = {
            "message_id": 26, "chat": {"id": 42}, "caption": "نمونه",
            "unknown_wire_field": {"nested": "untouched"},
        }
        self.payload["result"] = result
        for method, field, send in (
            ("sendPhoto", "photo", self.bot.send_photo),
            ("sendVideo", "video", self.bot.send_video),
            ("sendDocument", "document", self.bot.send_document),
        ):
            sent = await send(42, "FILE_ID", caption="نمونه")
            self.assertIsInstance(sent, bt.Message)
            self.assertEqual(sent.raw, result)
            self.assertEqual(sent.caption, "نمونه")
            called, _, body = self.calls[-1]
            self.assertEqual(called, method)
            self.assertEqual(json.loads(body), {"chat_id": 42, field: "FILE_ID", "caption": "نمونه"})

    async def test_multipart_reply_does_not_retry_on_missing_result_chat(self):
        with tempfile.TemporaryDirectory() as directory:
            local = Path(directory) / "guide.pdf"
            local.write_bytes(b"synthetic bytes")
            self.payload["result"] = {"message_id": 25}
            with self.assertRaisesRegex(bt.ResponseError, "sendDocument did not return a message"):
                await self.message.reply_document(local)
        self.assertEqual(len(self.calls), 1)
        method, content_type, content = self.calls[0]
        self.assertEqual(method, "sendDocument")
        self.assertTrue(content_type.startswith("multipart/form-data;"))
        parts = BytesParser(policy=policy.default).parsebytes(
            f"Content-Type: {content_type}\r\n\r\n".encode() + content
        )
        by_name = {
            part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
            for part in parts.iter_parts()
        }
        self.assertEqual(by_name, {
            "chat_id": b"42", "reply_to_message_id": b"17", "message_thread_id": b"19",
            "document": b"synthetic bytes",
        })

    async def test_raw_escape_and_api_rejection_are_unchanged(self):
        self.payload["result"] = ["arbitrary result"]
        self.assertEqual(
            await self.bot.call("sendMessage", chat_id=42, text="سلام"), ["arbitrary result"],
        )
        self.status = 429
        self.payload = {
            "ok": False, "error_code": 429, "description": "Synthetic rate limit",
            "parameters": {"retry_after": 5},
        }
        with self.assertRaises(bt.APIError) as caught:
            await self.message.reply_video("ID")
        self.assertEqual(caught.exception.retry_after, 5)
        self.assertEqual([method for method, _, _ in self.calls], ["sendMessage", "sendVideo"])
