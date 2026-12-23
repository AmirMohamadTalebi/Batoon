"""Offline regression fixtures for typed text and complete media downloads."""
from contextlib import chdir
import errno
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt


def attachment(file_id, **fields):
    return {"file_id": file_id, "file_unique_id": "synthetic-stable", **fields}


class RecoveredMediaSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_range_header_on_success_is_not_a_complete_file(self):
        requests = []

        def transport(request):
            requests.append(request.method)
            if request.method == "POST":
                return httpx.Response(200, json={"ok": True, "result": {"file_path": "demo.bin"}})
            return httpx.Response(200, content=b"half", headers={"Content-Range": "bytes 0-3/8"})

        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "absent" / "saved.bin"
            async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
                with self.assertRaisesRegex(bt.ResponseError, "Content-Range"):
                    await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", target)
            self.assertEqual(list(Path(root).iterdir()), [])
        self.assertEqual(requests, ["POST", "GET"])

    async def test_relative_destination_is_anchored_before_first_request(self):
        with tempfile.TemporaryDirectory() as root:
            original, moved = (Path(root) / name for name in ("original", "moved"))
            original.mkdir()
            moved.mkdir()

            async def transport(request):
                if request.method == "POST":
                    # Model code running during the asynchronous metadata lookup.
                    from os import chdir as change_dir

                    change_dir(moved)
                    return httpx.Response(200, json={"ok": True, "result": {"file_path": "demo.bin"}})
                return httpx.Response(200, content=b"complete")

            with chdir(original):
                expected = Path.cwd() / "downloaded" / "saved.bin"
                async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
                    saved = await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", "downloaded/saved.bin")
                self.assertEqual(saved, expected)
                self.assertEqual(saved.read_bytes(), b"complete")
                self.assertEqual(list(moved.iterdir()), [])

    async def test_dangling_symlink_destination_cannot_redirect_a_download(self):
        def no_request(request):
            self.fail("No request expected for existing destination symlink")

        with tempfile.TemporaryDirectory() as root:
            referent, destination = (Path(root) / name for name in ("missing", "destination"))
            try:
                destination.symlink_to(referent)
            except NotImplementedError:
                self.skipTest("Platform does not implement symlinks")
            except OSError as error:
                # Windows can deny just the symlink privilege (WinError 1314).
                # Do not silently skip unrelated failures such as bad paths.
                unsupported = {errno.EACCES, errno.EPERM, errno.ENOSYS, getattr(errno, "ENOTSUP", -1)}
                if error.errno in unsupported or getattr(error, "winerror", None) == 1314:
                    self.skipTest("Platform does not permit this symlink fixture")
                raise
            async with httpx.AsyncClient(transport=httpx.MockTransport(no_request)) as http:
                with self.assertRaises(FileExistsError):
                    await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", destination)
            self.assertTrue(destination.is_symlink())
            self.assertFalse(referent.exists())

    async def test_blank_file_path_is_unknown_but_raw_metadata_is_kept(self):
        payload = attachment("demo", file_path=" \t")

        def transport(request):
            self.assertTrue(request.url.path.endswith("/getFile"))
            return httpx.Response(200, json={"ok": True, "result": payload})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            info = await bt.Bot("SYNTHETIC", http_client=http).get_file("demo")
        self.assertIsNone(info.file_path)
        self.assertEqual(info.raw, payload)

    async def test_download_media_chooses_best_usable_photo_and_passes_options(self):
        bot = AsyncMock(spec=bt.Bot)
        bot.download_file.return_value = Path("/synthetic/result")
        message = bt.Message.from_dict(bot, {
            "message_id": 9, "chat": {"id": 42}, "document": {"malformed": True},
            "photo": [attachment(" ", width=99, height=99), attachment("small", width=2, height=3),
                      attachment("large", width=3, height=4), attachment("tie", width=4, height=3)],
        })
        self.assertEqual(await message.download_media("example.jpg", max_size=30), Path("/synthetic/result"))
        bot.download_file.assert_awaited_once_with("large", "example.jpg", max_size=30)

    async def test_unknown_or_ambiguous_media_does_nothing_until_explicit_choice(self):
        bot = AsyncMock(spec=bt.Bot)
        message = bt.Message.from_dict(bot, {"message_id": 9, "chat": {"id": 42}})
        with self.assertRaisesRegex(ValueError, "no downloadable media"):
            await message.download_media("example")
        message.raw["animation"] = attachment("animation", width=2, height=3, duration=4)
        message.raw["document"] = attachment("document")
        with self.assertRaisesRegex(ValueError, "multiple media types"):
            await message.download_media("example")
        bot.download_file.assert_not_awaited()
        await message.download_animation("example.gif")
        bot.download_file.assert_awaited_once_with("animation", "example.gif", max_size=None)

    async def test_typed_text_guards_ids_but_raw_escape_and_topic_defaults_survive(self):
        calls = []

        def transport(request):
            calls.append(json.loads(request.content))
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 1, "chat": {"id": 42}}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("SYNTHETIC", http_client=http)
            inbound = bt.Message.from_dict(bot, {"message_id": 9, "chat": {"id": 42}, "message_thread_id": 7})
            for key, invalid in (("reply_to_message_id", True), ("message_thread_id", "7")):
                with self.subTest(key=key):
                    for action in (lambda **params: bot.send_text(42, "text", **params),
                                   lambda **params: inbound.reply("text", **params),
                                   lambda **params: inbound.answer("text", **params),
                                   lambda **params: bot.send_photo(42, "synthetic-id", **params)):
                        with self.assertRaisesRegex(TypeError, key):
                            await action(**{key: invalid})
            self.assertEqual(calls, [])
            await inbound.answer("answer")
            await inbound.reply("reply")
            await bot.send_message(42, "raw", reply_to_message_id="7")
        self.assertEqual(calls, [
            {"chat_id": 42, "text": "answer", "message_thread_id": 7},
            {"chat_id": 42, "text": "reply", "reply_to_message_id": 9, "message_thread_id": 7},
            {"chat_id": 42, "text": "raw", "reply_to_message_id": "7"},
        ])
