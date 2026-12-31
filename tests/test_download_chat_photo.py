"""Download only currently reported chat-photo IDs, never unique IDs or URLs."""
from contextlib import chdir
from pathlib import Path
import json
import tempfile
import unittest

import httpx

import batoon as bt
from test_offline_network import block_external_network


_PHOTO = {
    "small_file_id": "private-small", "small_file_unique_id": "private-unique-small",
    "big_file_id": "private-big", "big_file_unique_id": "private-unique-big",
}
_CHAT = {"id": -42, "type": "channel", "username": "channel", "photo": _PHOTO}


class DownloadChatPhotoTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.requests = []
        self.chat = _CHAT
        self.file_override = {}
        self.content = b"image bytes"
        http = httpx.AsyncClient(transport=httpx.MockTransport(self.serve), trust_env=False, follow_redirects=True)
        self.addAsyncCleanup(http.aclose)
        self.bots = [
            bt.Bot("PRIVATE-TEST-TOKEN", http_client=http),
            bt.Bot("PRIVATE-TEST-TOKEN", http_client=http, platform="telegram"),
        ]

    def serve(self, request):
        if request.method == "GET":
            self.requests.append(("GET", request.url.path.rsplit("/", 1)[-1]))
            return httpx.Response(200, content=self.content)
        method = request.url.path.rsplit("/", 1)[-1]
        body = json.loads(request.content)
        self.requests.append((method, body))
        if method == "getChat":
            result = self.chat
        else:
            self.assertEqual(method, "getFile")
            file_id = body["file_id"]
            lookup = {self.chat["photo"][f"{size}_file_id"]: self.chat["photo"][f"{size}_file_unique_id"]
                      for size in ("small", "big")}
            result = {"file_path": "path/current.bin", "file_unique_id": lookup[file_id], **self.file_override}
        return httpx.Response(200, json={"ok": True, "result": result})

    async def test_fresh_lookup_uses_exact_selected_available_file_id(self):
        for bot in self.bots:
            with tempfile.TemporaryDirectory() as root:
                a, b = Path(root) / "small.jpg", Path(root) / "big.jpg"
                self.chat = _CHAT
                self.assertEqual(await bot.download_chat_photo(-42, a, size="small", max_size=len(self.content)), a)
                self.chat = {**_CHAT, "photo": {**_PHOTO, "big_file_id": "private-updated-id"}}
                self.assertEqual(await bot.download_chat_photo("@Channel", b), b)
                self.assertEqual(a.read_bytes(), self.content)
                self.assertEqual(b.read_bytes(), self.content)
                self.assertEqual(self.requests[-6:], [
                    ("getChat", {"chat_id": -42}), ("getFile", {"file_id": "private-small"}), ("GET", "current.bin"),
                    ("getChat", {"chat_id": "@Channel"}), ("getFile", {"file_id": "private-updated-id"}),
                    ("GET", "current.bin"),
                ])

    async def test_not_reported_is_none_but_invalid_metadata_is_an_error(self):
        with tempfile.TemporaryDirectory() as root:
            dest = Path(root) / "subdirectory" / "file.bin"
            for bot in self.bots:
                for absent in ({}, {"photo": None}):
                    self.chat = {"id": -42, "type": "channel", **absent}
                    self.assertIsNone(await bot.download_chat_photo(-42, dest))
                for broken in (False, [], {}, "private-malformed", {
                    **_PHOTO, "small_file_id": "https://example.invalid/private",
                }):
                    self.chat = {**_CHAT, "photo": broken}
                    with self.assertRaisesRegex(bt.ResponseError, "photo") as caught:
                        await bot.download_chat_photo(-42, dest)
                    self.assertNotIn("private-malformed", str(caught.exception))
                    self.assertIsNone(caught.exception.__context__)
            self.assertEqual(list(Path(root).iterdir()), [])
        self.assertTrue(all(op == "getChat" for op, _ in self.requests))

    async def test_wrong_target_and_wrong_file_identity_stop_before_get(self):
        with tempfile.TemporaryDirectory() as root:
            dest = Path(root) / "file.jpg"
            for bot in self.bots:
                for target, result in (("-00042", {**_CHAT, "id": -41}), ("@channel", {**_CHAT, "username": "other"}),
                                       ("@channel", {**_CHAT, "username": None}), ("@Kchannel", {**_CHAT, "username": "Kchannel"})):
                    self.chat = result
                    with self.assertRaisesRegex(bt.ResponseError, "requested chat"):
                        await bot.download_chat_photo(target, dest)
                    self.assertEqual(self.requests[-1][0], "getChat")
                self.chat = _CHAT
                for value in (None, "private-other-identity", False):
                    self.file_override = {"file_unique_id": value}
                    with self.assertRaisesRegex(bt.ResponseError, "requested chat photo") as caught:
                        await bot.download_chat_photo(-42, dest)
                    self.assertNotIn("private-other-identity", str(caught.exception))
                    self.assertEqual(self.requests[-1][0], "getFile")
            self.assertEqual(list(Path(root).iterdir()), [])
        self.assertNotIn("GET", [op for op, _ in self.requests])

    async def test_bad_options_existing_destination_and_actual_byte_cap(self):
        bot = self.bots[0]
        with tempfile.TemporaryDirectory() as root:
            dest = Path(root) / "file.jpg"
            for args, kwargs in (
                ((True, dest), {}), ((0, dest), {}), (("-00", dest), {}), (("arbitrary name", dest), {}),
                ((str(2**63), dest), {}), ((str(-(2**63 + 1)), dest), {}),
                ((-42, dest), {"size": "original"}), ((-42, dest), {"size": True}),
                ((-42, dest), {"max_size": False}), ((-42, dest), {"max_size": -1}), ((-42, ""), {}),
            ):
                with self.assertRaises((TypeError, ValueError)):
                    await bot.download_chat_photo(*args, **kwargs)
            dest.write_bytes(b"existing")
            with self.assertRaises(FileExistsError):
                await bot.download_chat_photo(-42, dest)
            self.assertEqual(dest.read_bytes(), b"existing")
            self.assertEqual(self.requests, [])
            dest.unlink()
            with self.assertRaises(bt.FileTooLargeError):
                await bot.download_chat_photo(-42, dest, max_size=len(self.content) - 1)
            self.assertEqual(list(Path(root).iterdir()), [])
        self.assertEqual([op for op, _ in self.requests], ["getChat", "getFile", "GET"])

    async def test_local_destination_anchored_before_metadata_await(self):
        class WorkingDirectoryBot(bt.Bot):
            async def get_chat(self, chat_id):
                # Change cwd during the metadata await; download must still
                # use the caller's initial destination and not the new cwd.
                import os
                os.chdir(other)
                return await super().get_chat(chat_id)

        with tempfile.TemporaryDirectory() as left, tempfile.TemporaryDirectory() as other:
            async with httpx.AsyncClient(transport=httpx.MockTransport(self.serve), trust_env=False) as http:
                with chdir(left):
                    result = await WorkingDirectoryBot("SYNTHETIC", http_client=http).download_chat_photo(-42, "photo.jpg")
            self.assertEqual(result, Path(left) / "photo.jpg")
            self.assertEqual(list(Path(other).iterdir()), [])
