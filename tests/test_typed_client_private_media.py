"""Deferred, synthetic transport checks for typed media and file requests."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx

import batoon as bt


class TypedPrivateMediaTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.respond = lambda request: httpx.Response(200, json={
            "ok": True, "result": {"message_id": 81, "chat": {"id": 4}},
        })

        async def handler(request):
            self.calls.append((request, await request.aread()))
            return self.respond(request)

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True,
                                      trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic-typed-media-token", http_client=self.http)

    async def test_invalid_inputs_stop_before_transport_or_opening_upload(self):
        cases = (
            (self.bot.send_document, (True, Path("never-open.txt")), {}, TypeError),
            (self.bot.send_photo, (4, " "), {}, ValueError),
            (self.bot.send_photo, (4, "attach://not_a_local_upload"), {}, ValueError),
            (self.bot.send_voice, (4, "file-ID"), {"caption": "ش" * 4097}, ValueError),
            (self.bot.send_audio, (4, "file-ID"), {"caption": 10}, TypeError),
            (self.bot.send_media_group, ("\ud800", [bt.AlbumPhoto(Path("never-open.jpg"))]), {}, ValueError),
            (self.bot.send_media_group, (4, [bt.AlbumPhoto(Path("never-open.jpg")),
                                               bt.AlbumPhoto("another", caption="\ud800")]), {}, ValueError),
            (self.bot.send_contact, (4, "+0015\ud800", "نام"), {}, ValueError),
            (self.bot.send_location, (True, 1, 2), {}, TypeError),
            (self.bot.get_chat, ("\ud800",), {}, ValueError),
            (self.bot.get_chat_members_count, (True,), {}, TypeError),
            (self.bot.get_chat_administrators, (" ",), {}, ValueError),
            (self.bot.get_file, (None,), {}, TypeError),
            (self.bot.get_file, (" ",), {}, ValueError),
            (self.bot.download_file, ("\ud800", Path("never-created.txt")), {}, ValueError),
            (self.bot.download_file, ("file-ID", ""), {}, ValueError),
            (self.bot.download_file, ("file-ID", 10), {}, TypeError),
        )
        with patch("batoon.client._open_upload_stream", side_effect=AssertionError("validation must precede local file open")):
            for method, args, kwargs, kind in cases:
                with self.subTest(method=method.__name__, kind=kind), self.assertRaises(kind):
                    await method(*args, **kwargs)
        self.assertEqual(self.calls, [])

    async def test_protected_typed_requests_do_not_follow_injected_client_redirect_policy(self):
        self.respond = lambda request: httpx.Response(
            307, headers={"Location": "https://redirect.invalid/echo"},
            json={"ok": True, "result": {"message_id": 81, "chat": {"id": 4}}},
        )
        for method, args in (
            (self.bot.send_contact, (4, "+0001", "نام")),
            (self.bot.send_photo, (4, "sample-file-id")),
            (self.bot.send_media_group, (4, [bt.AlbumPhoto("sample-file-id")])),
            (self.bot.get_file, ("sample-file-id",)),
            (self.bot.get_chat_members_count, (4,)),
        ):
            with self.subTest(method=method.__name__), self.assertRaisesRegex(bt.ResponseError, "307"):
                await method(*args)
        self.assertEqual(len(self.calls), 5)
        self.assertTrue(all(request.url.host == "tapi.bale.ai" for request, _ in self.calls))

    async def test_typed_rejection_is_redacted_but_diagnostics_and_file_classification_remain(self):
        self.respond = lambda request: httpx.Response(429, json={"ok": False, "error_code": 429,
            "description": "a private contact or media reference", "parameters": {"retry_after": 3}})
        with self.assertRaises(bt.APIError) as typed:
            await self.bot.send_contact(4, "+0098", "نام")
        self.assertEqual((typed.exception.status_code, typed.exception.error_code,
                          typed.exception.retry_after), (429, 429, 3))
        self.assertNotIn("a private contact", typed.exception.description)
        with self.assertRaises(bt.APIError) as raw:
            await self.bot.call("sendContact", chat_id=4, phone_number="+0098", first_name="نام")
        self.assertIn("a private contact", raw.exception.description)
        self.respond = lambda request: httpx.Response(400, json={"ok": False, "error_code": 400,
            "description": "Bad Request: File not found."})
        for method, args in ((self.bot.get_file, ("missing",)), (self.bot.send_photo, (4, "missing"))):
            with self.subTest(method=method.__name__), self.assertRaises(bt.FileUnavailableError) as missing:
                await method(*args)
            self.assertEqual(missing.exception.description, "Bale file is unavailable.")

    async def test_remote_audio_voice_animation_and_sticker_share_file_unavailable_error(self):
        methods = (
            (self.bot.send_audio, "sendAudio"),
            (self.bot.send_voice, "sendVoice"),
            (self.bot.send_animation, "sendAnimation"),
            (self.bot.send_sticker, "sendSticker"),
        )
        self.respond = lambda request: httpx.Response(400, json={
            "ok": False, "error_code": 400, "description": "Bad Request: File not found.",
        })
        for method, api_name in methods:
            with self.subTest(method=api_name), self.assertRaises(bt.FileUnavailableError) as missing:
                await method(4, "expired-file-ID")
            self.assertEqual(missing.exception.description, "Bale file is unavailable.")
            self.assertEqual(missing.exception.status_code, 400)
        self.assertEqual(
            [request.url.path.rsplit("/", 1)[-1] for request, _ in self.calls],
            [api_name for _, api_name in methods],
        )

        # A local upload or a generic failure is not proof of an unavailable
        # remote file, even when it uses one of these same media methods.
        with tempfile.TemporaryDirectory() as directory:
            local = Path(directory, "voice.ogg")
            local.write_bytes(b"synthetic upload")
            with self.assertRaises(bt.APIError) as upload:
                await self.bot.send_voice(4, local)
        self.assertNotIsInstance(upload.exception, bt.FileUnavailableError)
        self.respond = lambda request: httpx.Response(400, json={
            "ok": False, "error_code": 400, "description": "Bad Request: Could not send file.",
        })
        with self.assertRaises(bt.APIError) as generic:
            await self.bot.send_voice(4, "possibly-valid-file-ID")
        self.assertNotIsInstance(generic.exception, bt.FileUnavailableError)

    async def test_unknown_delivery_has_no_transport_context_and_is_not_retried(self):
        def timeout(request):
            raise httpx.ReadTimeout("synthetic private URL detail", request=request)

        self.respond = timeout
        with self.assertRaises(bt.NetworkError) as raised:
            await self.bot.send_location(4, 36, 51)
        self.assertEqual(len(self.calls), 1)
        self.assertIsNone(raised.exception.__context__)
        self.assertNotIn("synthetic private URL detail", str(raised.exception))

    async def test_wire_values_are_not_rewritten_and_unicode_caption_counts_characters(self):
        await self.bot.send_voice("@example", "https://example.invalid/voice.ogg", caption="ش" * 4096)
        await self.bot.send_contact(4, "+0098", "نام", last_name="")
        self.assertEqual(json.loads(self.calls[0][1]), {
            "chat_id": "@example", "voice": "https://example.invalid/voice.ogg", "caption": "ش" * 4096,
        })
        self.assertEqual(json.loads(self.calls[1][1]), {
            "chat_id": 4, "phone_number": "+0098", "first_name": "نام", "last_name": "",
        })
