"""Documented audio, voice, and animation transport, with no live Bale calls."""
import json
import os
import stat
import tempfile
import unittest
from contextlib import chdir
from errno import EACCES, ENOENT
from email import policy
from email.parser import BytesParser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx

import batoon as bt
from batoon.client import _check_upload_path


class CommonMediaSendTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.response = {"ok": True, "result": {"message_id": 19, "chat": {"id": 42}}}
        self.status_code = 200

        async def handle(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.method, "POST")
            content_type = request.headers["content-type"]
            content = await request.aread()
            method = request.url.path.rsplit("/", 1)[-1]
            if content_type == "application/json":
                self.calls.append((method, json.loads(content)))
            else:
                header = f"Content-Type: {content_type}\r\n\r\n".encode()
                parts = BytesParser(policy=policy.default).parsebytes(header + content)
                self.calls.append((method, {
                    part.get_param("name", header="content-disposition"): (
                        (part.get_filename(), part.get_payload(decode=True))
                        if part.get_filename() else part.get_payload(decode=True)
                    )
                    for part in parts.iter_parts()
                }))
            return httpx.Response(self.status_code, json=self.response)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        self.addAsyncCleanup(client.aclose)
        self.bot = bt.Bot("synthetic-token", http_client=client)

    async def test_audio_file_id_omits_optional_fields_and_returns_message(self):
        sent = await self.bot.send_audio(42, "AUDIO_FILE_ID")
        self.assertIsInstance(sent, bt.Message)
        self.assertEqual(sent.message_id, 19)
        self.assertEqual(self.calls, [("sendAudio", {"chat_id": 42, "audio": "AUDIO_FILE_ID"})])

    async def test_audio_url_passes_all_documented_options_and_inline_keys(self):
        keyboard = bt.InlineKeyboard().row(bt.InlineButton.callback("راهنما", "help"))
        await self.bot.send_audio(
            "@example", "https://example.com/lesson.mp3", caption="درس اول",
            reply_to_message_id=5, reply_markup=keyboard, message_thread_id=6,
        )
        self.assertEqual(self.calls, [("sendAudio", {
            "chat_id": "@example", "audio": "https://example.com/lesson.mp3",
            "caption": "درس اول", "reply_to_message_id": 5,
            "reply_markup": keyboard.to_dict(), "message_thread_id": 6,
        })])

    async def test_voice_upload_with_typed_reply_menu_and_topic(self):
        keyboard = bt.ReplyKeyboardMarkup().row("ادامه")
        with tempfile.TemporaryDirectory() as directory:
            media = Path(directory) / "voice.ogg"
            media.write_bytes(b"synthetic voice")
            sent = await self.bot.send_voice(
                42, media, caption="پیام اول", reply_to_message_id=5,
                reply_markup=keyboard, message_thread_id=6,
            )
        self.assertIsInstance(sent, bt.Message)
        self.assertEqual(len(self.calls), 1)
        method, fields = self.calls[0]
        self.assertEqual(method, "sendVoice")
        self.assertEqual(json.loads(fields.pop("reply_markup")), {"keyboard": [["ادامه"]]})
        self.assertEqual(fields, {
            "chat_id": b"42", "voice": ("voice.ogg", b"synthetic voice"),
            "caption": "پیام اول".encode(), "reply_to_message_id": b"5",
            "message_thread_id": b"6",
        })

    async def test_animation_file_upload_uses_animation_field_and_can_clear_menu(self):
        with tempfile.TemporaryDirectory() as directory:
            media = Path(directory) / "demo.gif"
            media.write_bytes(b"synthetic GIF")
            sent = await self.bot.send_animation(42, media, reply_markup=bt.ReplyKeyboardRemove())
        self.assertIsInstance(sent, bt.Message)
        self.assertEqual(len(self.calls), 1)
        method, fields = self.calls[0]
        self.assertEqual(method, "sendAnimation")
        self.assertEqual(json.loads(fields.pop("reply_markup")), {"remove_keyboard": True})
        self.assertEqual(fields, {"chat_id": b"42", "animation": ("demo.gif", b"synthetic GIF")})

    async def test_animation_url_passed_through_with_raw_markup(self):
        keyboard = {"keyboard": [["راهنما"]]}
        url = "http://example.com/demo.gif"
        await self.bot.send_animation(
            42, url, reply_to_message_id=5, reply_markup=keyboard, message_thread_id=6,
        )
        self.assertEqual(self.calls, [("sendAnimation", {
            "chat_id": 42, "animation": url, "reply_to_message_id": 5,
            "reply_markup": keyboard, "message_thread_id": 6,
        })])
        self.assertEqual(keyboard, {"keyboard": [["راهنما"]]})

    async def test_voice_model_can_reply_and_empty_caption_is_preserved(self):
        sent = await self.bot.send_voice(42, "VOICE_FILE_ID", caption="")
        await sent.reply("پایان")
        self.assertEqual(self.calls, [
            ("sendVoice", {"chat_id": 42, "voice": "VOICE_FILE_ID", "caption": ""}),
            ("sendMessage", {"chat_id": 42, "text": "پایان", "reply_to_message_id": 19}),
        ])

    @unittest.skipUnless(os.name == "posix", "uses native POSIX filename encoding")
    async def test_upload_directory_must_fit_local_encoding_but_is_not_sent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            invalid = root / "synthetic-private-dir\ud800" / "voice.ogg"
            with self.assertRaisesRegex(ValueError, "local filesystem encoding") as caught:
                await self.bot.send_voice(42, invalid)
            self.assertNotIn("synthetic-private-dir", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
            self.assertEqual(self.calls, [])

            local_parent = root / os.fsdecode(b"local-bytes-\xff")
            local_parent.mkdir()
            media = local_parent / "voice.ogg"
            media.write_bytes(b"synthetic voice")
            await self.bot.send_voice(42, media)
            self.assertEqual(self.calls, [("sendVoice", {
                "chat_id": b"42", "voice": ("voice.ogg", b"synthetic voice"),
            })])

    async def test_local_upload_filesystem_errors_do_not_reveal_source_path(self):
        with tempfile.TemporaryDirectory() as directory:
            private = Path(directory) / "synthetic-private-upload-directory"
            private.mkdir()
            media = private / "attachment.ogg"
            with self.assertRaisesRegex(FileNotFoundError, "voice file was not found") as missing:
                await self.bot.send_voice(42, media)
            self.assertEqual(missing.exception.errno, ENOENT)
            self.assertIsNone(missing.exception.filename)
            self.assertIsNone(missing.exception.__context__)
            self.assertNotIn(private.name, str(missing.exception))

            media.write_bytes(b"synthetic upload")
            with patch("batoon.client._open_upload_stream",
                       side_effect=PermissionError(EACCES, "synthetic denial", str(media))):
                with self.assertRaisesRegex(PermissionError, "voice file cannot be accessed") as denied:
                    await self.bot.send_voice(42, media)
            self.assertEqual(denied.exception.errno, EACCES)
            self.assertIsNone(denied.exception.filename)
            self.assertIsNone(denied.exception.__context__)
            self.assertNotIn(private.name, str(denied.exception))

            stream = media.open("rb")
            with (
                patch("batoon.client._open_upload_stream", return_value=stream),
                patch("batoon.client.os.fstat", side_effect=PermissionError(EACCES, "denied", str(media))),
            ):
                with self.assertRaisesRegex(PermissionError, "voice file cannot be accessed") as failed_inspection:
                    await self.bot.send_voice(42, media)
            self.assertTrue(stream.closed)
            self.assertIsNone(failed_inspection.exception.filename)
            self.assertIsNone(failed_inspection.exception.__context__)
        self.assertEqual(self.calls, [])

    async def test_relative_upload_keeps_preflight_directory_when_process_cwd_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "original"
            alternate = root / "alternate"
            original.mkdir()
            alternate.mkdir()
            (original / "attachment.ogg").write_bytes(b"intended")
            (alternate / "attachment.ogg").write_bytes(b"wrong file")

            def switch_after_preflight(path, field):
                _check_upload_path(path, field)
                os.chdir(alternate)

            with chdir(original), patch("batoon.client._check_upload_path", side_effect=switch_after_preflight):
                await self.bot.send_voice(42, Path("attachment.ogg"))

        self.assertEqual(self.calls, [("sendVoice", {
            "chat_id": b"42", "voice": ("attachment.ogg", b"intended"),
        })])

    async def test_local_upload_checks_the_opened_handle_before_sending(self):
        for field, upload in (
            ("audio", lambda path: self.bot.send_audio(42, path)),
            ("photo", self.bot.set_my_profile_photo),
            ("sticker", lambda path: self.bot.upload_sticker_file(42, path)),
        ):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as directory:
                media = Path(directory) / "attachment.png"
                media.write_bytes(b"synthetic upload")
                with media.open("rb") as stream:
                    fd = stream.fileno()
                    # The pathname still looks regular; simulate a different opened handle.
                    with (
                        patch("batoon.client._open_upload_stream", return_value=stream),
                        patch("batoon.client.os.fstat", return_value=SimpleNamespace(st_mode=stat.S_IFIFO)) as check,
                    ):
                        with self.assertRaisesRegex(ValueError, rf"{field} must point to a regular local file"):
                            await upload(media)
                    check.assert_called_once_with(fd)
                    self.assertTrue(stream.closed)
        self.assertEqual(self.calls, [])

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "mkfifo") and hasattr(os, "O_NONBLOCK"),
                         "requires POSIX FIFO and nonblocking open")
    async def test_local_upload_does_not_wait_if_file_is_replaced_by_fifo_during_open(self):
        for upload, label in (
            (lambda path: self.bot.send_audio(42, path), "audio"),
            (lambda path: self.bot.send_media_group(42, [bt.AlbumPhoto(path)]), "Album item 1 media"),
        ):
            with self.subTest(label=label), tempfile.TemporaryDirectory() as directory:
                media = Path(directory) / "attachment.jpg"
                media.write_bytes(b"synthetic upload")
                fifo = media.with_name("replacement")
                os.mkfifo(fifo)
                real_open = os.open

                def swap_at_open(path, flags):
                    self.assertEqual(Path(path), media)
                    self.assertTrue(flags & os.O_NONBLOCK, "open must not wait for a FIFO writer")
                    fifo.replace(media)
                    return real_open(path, flags)

                # If the helper stops using this opener, replacement never occurs,
                # so the regression test itself cannot get stuck in a blocking open.
                with patch("batoon._upload.os.open", side_effect=swap_at_open) as opener:
                    with self.assertRaisesRegex(ValueError, rf"{label}.*regular"):
                        await upload(media)
                    opener.assert_called_once()
        self.assertEqual(self.calls, [])

    async def test_invalid_media_missing_file_and_undocumented_options_do_not_send(self):
        with self.assertRaises(TypeError):
            await self.bot.send_audio(42, 5)
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(FileNotFoundError):
            await self.bot.send_audio(42, Path(directory) / "missing.mp3")
        with self.assertRaises(TypeError):
            await self.bot.send_animation(42, "GIF_ID", caption="not documented")
        with self.assertRaises(TypeError):
            await self.bot.send_audio(42, "AUDIO_ID", performer="not documented")
        self.assertEqual(self.calls, [])

    async def test_malformed_result_and_api_error_surface_without_retry(self):
        self.response = {"ok": True, "result": {"message_id": True, "chat": {"id": 42}}}
        with self.assertRaisesRegex(bt.ResponseError, "sendAudio did not return a message"):
            await self.bot.send_audio(42, "AUDIO_FILE_ID")
        self.response = {"ok": False, "error_code": 400, "description": "Synthetic bad request"}
        self.status_code = 400
        with self.assertRaises(bt.APIError) as error:
            await self.bot.send_voice(42, "VOICE_FILE_ID")
        self.assertEqual(error.exception.error_code, 400)
        self.assertEqual(len(self.calls), 2)
