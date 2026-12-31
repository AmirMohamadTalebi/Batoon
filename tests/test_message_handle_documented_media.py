"""Saved audio, voice and animation replies; synthetic provider calls only."""

from dataclasses import replace
from email import policy
from email.parser import BytesParser
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import batoon as bt
import httpx
from test_offline_network import block_external_network


class SavedDocumentedMediaTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.response = {"message_id": 19, "date": 5, "chat": {"id": -42, "type": "group"},
                         "message_thread_id": 3}
        self.error = False

        async def respond(request):
            body = await request.aread()
            method = request.url.path.rsplit("/", 1)[-1]
            content_type = request.headers["content-type"]
            if content_type == "application/json":
                fields = json.loads(body)
            else:
                parts = BytesParser(policy=policy.default).parsebytes(
                    f"Content-Type: {content_type}\r\n\r\n".encode("ascii") + body,
                )
                fields = {
                    part.get_param("name", header="content-disposition"): (
                        (part.get_filename(), part.get_payload(decode=True))
                        if part.get_filename() is not None else part.get_payload(decode=True)
                    )
                    for part in parts.iter_parts()
                }
            self.calls.append((method, fields))
            if self.error:
                return httpx.Response(400, json={"ok": False, "description": "Synthetic failure"})
            return httpx.Response(200, json={"ok": True, "result": self.response})

        http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bots = tuple(bt.Bot("SYNTHETIC_SAVED_MEDIA", platform=p, http_client=http)
                          for p in ("bale", "telegram"))

    def handle(self, bot, thread=3):
        original = bt.MessageHandle(bot, chat_id=-42, message_id=8, thread_id=thread)
        return bt.MessageHandle.from_dict(bot, json.loads(json.dumps(original.to_dict())))

    async def test_native_json_all_methods_fixed_saved_reply_and_topics(self):
        markup = bt.InlineKeyboard(bt.InlineRow(bt.InlineButton.callback("ادامه", "continue")))
        for bot in self.bots:
            self.calls.clear()
            omitting_thread = self.handle(bot, thread=None)
            handle = self.handle(bot)
            quote = {"reply_parameters": {"message_id": 8}} if bot.platform == "telegram" else {
                "reply_to_message_id": 8,
            }
            self.assertEqual(self.calls, [])
            self.response["message_thread_id"] = 3
            first = await handle.reply_audio("AUDIO-ID", caption="", reply_markup=markup)
            self.assertIsInstance(first, bt.Message)
            self.assertEqual((first.chat_id, first.message_id), (-42, 19))
            await handle.reply_voice("VOICE-ID", caption="جواب نمونه")
            await handle.reply_animation("https://example.invalid/demo.gif", reply_markup=bt.ReplyKeyboardRemove())
            self.assertEqual(self.calls, [
                ("sendAudio", {"chat_id": -42, "audio": "AUDIO-ID", "caption": "",
                               "reply_markup": markup.to_dict(), "message_thread_id": 3, **quote}),
                ("sendVoice", {"chat_id": -42, "voice": "VOICE-ID", "caption": "جواب نمونه",
                               "message_thread_id": 3, **quote}),
                ("sendAnimation", {"chat_id": -42, "animation": "https://example.invalid/demo.gif",
                                    "reply_markup": {"remove_keyboard": True}, "message_thread_id": 3, **quote}),
            ])
            self.response.pop("message_thread_id")
            await omitting_thread.reply_audio("ID")
            self.assertEqual(self.calls[-1], ("sendAudio", {"chat_id": -42, "audio":"ID", **quote}))
            self.assertEqual((handle.chat_id, handle.message_id, handle.thread_id), (-42, 8, 3))

    async def test_native_multipart_uses_only_explicit_local_fixture_basename(self):
        for bot in self.bots:
            handle = self.handle(bot)
            self.calls.clear()
            with tempfile.TemporaryDirectory(prefix="synthetic-private-folder-") as folder:
                media_types = (("audio", "sendAudio", "demo.mp3"),
                               ("voice", "sendVoice", "demo.ogg"),
                               ("animation", "sendAnimation", "demo.gif"))
                for field, method, filename in media_types:
                    path = Path(folder) / filename
                    path.write_bytes(b"\x00\x01")
                    options = {"caption": "نمونه"} if field != "animation" else {}
                    before = len(self.calls)
                    await getattr(handle, "reply_" + field)(
                        path, reply_markup=bt.ReplyKeyboardMarkup().row("بعدی"), **options,
                    )
                    self.assertEqual(len(self.calls), before+1)
                    expected = {"chat_id": b"-42", field: (filename, b"\x00\x01"),
                                "message_thread_id": b"3"}
                    actual_method, actual = self.calls[-1]
                    # Compare serialized nested JSON semantically, not spacing.
                    self.assertEqual(actual_method, method)
                    self.assertEqual(json.loads(actual["reply_markup"]), {"keyboard":[["بعدی"]]})
                    del actual["reply_markup"]
                    if field != "animation":
                        expected["caption"] = "نمونه".encode("utf-8")
                    if bot.platform == "telegram":
                        self.assertEqual(json.loads(actual.pop("reply_parameters")), {"message_id": 8})
                    else:
                        expected["reply_to_message_id"] = b"8"
                    self.assertEqual(actual, expected)
                    self.assertNotIn("synthetic-private-folder", repr(actual))
            self.assertEqual(len(self.calls), 3)

    async def test_preflight_and_no_new_legacy_generic_lanes(self):
        for bot in self.bots:
            handle = self.handle(bot)
            self.calls.clear()
            for field in ("audio", "voice", "animation"):
                method = getattr(handle, "reply_"+field)
                for value in (None, False, "", " ", "attach://PRIVATE", "PRIVATE\ud800"):
                    with self.assertRaises((TypeError, ValueError)) as caught:
                        await method(value)
                    self.assertNotIn("PRIVATE", str(caught.exception))
                for override in ({"chat_id": 1}, {"message_thread_id": 99}, {"reply_to_message_id":99},
                                 {"reply_markup":[]}, {"reply_markup":"PRIVATE"}):
                    with self.assertRaises(TypeError):
                        await method("ID", **override)
                with self.assertRaises(ValueError):
                    await handle.reply_media(field, "ID")
            with self.assertRaises(TypeError):
                await handle.reply_animation("ID", caption="not a native animation option")
            for method in (handle.reply_audio, handle.reply_voice):
                limit = 1024 if bot.platform == "telegram" else 4096
                for bad in (True, "PRIVATE\ud800", "x"*(limit+1)):
                    with self.assertRaises((ValueError,TypeError)) as caught:
                        await method("ID", caption=bad)
                    self.assertNotIn("PRIVATE", str(caught.exception))
            self.assertEqual(self.calls, [])
            with tempfile.TemporaryDirectory(prefix="synthetic-private-") as folder:
                missing = Path(folder) / "missing.ogg"
                with self.assertRaises(FileNotFoundError):
                    await handle.reply_voice(missing)
                self.assertEqual(self.calls, [])

    async def test_failed_once_and_reported_receipt_mismatch_never_retry(self):
        for bot in self.bots:
            handle = self.handle(bot)
            self.calls.clear()
            self.error = True
            with self.assertRaises(bt.APIError):
                await handle.reply_voice("ID")
            self.assertEqual(len(self.calls),1)
            self.error = False
            for field, response in (
                ("audio", {"message_id":19,"date":5,"chat":{"id":-7,"type":"group"},"message_thread_id":3}),
                ("voice", {"message_id":19,"date":5,"chat":{"id":-42,"type":"group"},"message_thread_id":4}),
                ("animation", {"message_id":True,"date":5,"chat":{"id":-42,"type":"group"},"message_thread_id":3}),
            ):
                self.response = response
                before = len(self.calls)
                with self.assertRaises(bt.ResponseError):
                    await getattr(handle, "reply_"+field)("ID")
                self.assertEqual(len(self.calls),before+1)
            if bot.platform == "telegram":
                self.response = {"message_id":19,"date":5,"chat":{"id":-42,"type":"group"},
                                 "message_thread_id":3,"business_connection_id":"synthetic-private"}
                before = len(self.calls)
                with self.assertRaises(bt.ResponseError):
                    await handle.reply_animation("ID")
                self.assertEqual(len(self.calls),before+1)

            valid = bt.Message.from_dict(bot, {
                "message_id":19,"date":5,"chat":{"id":-42,"type":"group"},"message_thread_id":3,
            })
            malformed = replace(valid, raw={**valid.raw,"message_id":20})
            with patch.object(bot,"send_audio",return_value=malformed) as delegated:
                with self.assertRaises(bt.ResponseError):
                    await handle.reply_audio("ID")
                delegated.assert_awaited_once_with(-42,"ID",reply_to_message_id=8,message_thread_id=3)
            self.assertEqual((handle.chat_id,handle.message_id,handle.thread_id),(-42,8,3))

    async def test_same_plain_file_reference_preflight_as_existing_saved_media(self):
        for bot in self.bots:
            handle = self.handle(bot)
            valid = bt.Message.from_dict(bot, {
                "message_id":19,"date":5,"chat":{"id":-42,"type":"group"},"message_thread_id":3,
            })
            class Reference(str):
                def strip(self):
                    raise AssertionError("saved wrapper must not introduce custom string hook")
            for field in ("audio","voice","animation"):
                with patch.object(bot,"send_"+field,return_value=valid) as delegate:
                    method=getattr(handle,"reply_"+field)
                    for bad in ("", "attach://PRIVATE", "PRIVATE\ud800"):
                        with self.assertRaises(ValueError):
                            await method(bad)
                    delegate.assert_not_awaited()
                    reference=Reference("FILE-ID")
                    self.assertIs(await method(reference),valid)
                    self.assertIs(delegate.await_args.args[1],reference)
                    delegate.assert_awaited_once()
            self.assertEqual(self.calls,[])
