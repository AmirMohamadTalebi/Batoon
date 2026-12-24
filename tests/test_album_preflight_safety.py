"""Synthetic album metadata/files only; invalid resources never reach HTTP."""

import errno
import json
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import httpx

import batoon as bt
from test_offline_network import block_external_network


class AlbumPreflightSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.photo = root / "private-cover.jpg"
        self.video = root / "private-video.mp4"
        self.photo.write_bytes(b"synthetic-photo")
        self.video.write_bytes(b"synthetic-video")
        self.enterContext(block_external_network())
        self.calls = []

        def transport(request):
            body = json.loads(request.content)
            self.calls.append(body)
            return httpx.Response(200, json={"ok": True, "result": [
                {"message_id": number, "chat": {"id": 42}} for number, _ in enumerate(body["media"], 10)
            ]})

        http = httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("SYNTHETIC_ALBUM", http_client=http)

    async def test_complete_metadata_and_path_preflight_before_opening_first_file(self):
        missing = self.photo.with_name("private-thumb.jpg")
        malformed = (
            (bt.AlbumVideo(self.video, thumbnail=missing), FileNotFoundError, "thumbnail"),
            (bt.AlbumPhoto(self.photo.parent), IsADirectoryError, "media"),
            (bt.AlbumPhoto("  AtTaCh://private-placeholder"), ValueError, "media"),
            (bt.AlbumPhoto("bad-reference-private\ud800"), ValueError, "media"),
            (bt.AlbumPhoto("id", caption="private-caption\ud800"), ValueError, "caption"),
            (bt.AlbumPhoto(Path("private-filename\ud800")), ValueError, "filename"),
            (bt.AlbumVideo("id", width=-1), ValueError, "width"),
            (bt.AlbumVideo("id", height=True), TypeError, "height"),
        )
        with patch("batoon.album._open_upload_stream", side_effect=AssertionError("No files should be opened")):
            for item, error, field in malformed:
                with self.subTest(field=field), self.assertRaisesRegex(error, f"Album item 2.*{field}") as caught:
                    await self.bot.send_media_group(42, [bt.AlbumPhoto(self.photo), item])
                self.assertNotIn("private-", str(caught.exception))
                self.assertIsNone(caught.exception.__context__)
        self.assertEqual(self.calls, [])

    async def test_unsupported_special_local_resource_never_opens(self):
        original_stat = Path.stat

        def controlled_stat(path, *args, **kwargs):
            if path == self.video:
                return SimpleNamespace(st_mode=stat.S_IFIFO)
            return original_stat(path, *args, **kwargs)

        with (patch.object(Path, "stat", controlled_stat),
              patch("batoon.album._open_upload_stream", side_effect=AssertionError("No file opens")),
              self.assertRaisesRegex(ValueError, "Album item 2 media must be a regular file")):
            await self.bot.send_media_group(42, [bt.AlbumPhoto(self.photo), bt.AlbumVideo(self.video)])
        self.assertEqual(self.calls, [])

    async def test_late_file_open_failure_closes_earlier_handle_and_redacts_path(self):
        opened = []
        original_open = Path.open

        def controlled_open(path, *args, **kwargs):
            if path == self.video:
                raise FileNotFoundError(2, "Synthetic late change", str(path))
            file = original_open(path, "rb")
            opened.append(file)
            return file

        with patch("batoon.album._open_upload_stream", controlled_open):
            with self.assertRaisesRegex(FileNotFoundError, "Album item 2 media") as caught:
                await self.bot.send_media_group(42, [bt.AlbumPhoto(self.photo), bt.AlbumVideo(self.video)])
        self.assertEqual(len(opened), 1)
        self.assertTrue(opened[0].closed)
        self.assertEqual(caught.exception.errno, errno.ENOENT)
        self.assertIsNone(caught.exception.filename)
        self.assertNotIn("private-video", str(caught.exception))
        self.assertIsNone(caught.exception.__context__)
        self.assertEqual(self.calls, [])

    async def test_native_album_error_retains_errno_without_exposing_path(self):
        private_path = str(self.video)
        for error, expected, code in (
            (NotADirectoryError, FileNotFoundError, errno.ENOTDIR),
            (PermissionError, PermissionError, errno.EACCES),
            (OSError, OSError, errno.EMFILE),
        ):
            failure = error(code, "private-native-message", private_path)
            with (self.subTest(errno=code),
                  patch("batoon.album._open_upload_stream", side_effect=failure),
                  self.assertRaisesRegex(expected, "Album item 1 media") as caught):
                await self.bot.send_media_group(42, [bt.AlbumVideo(self.video)])
            self.assertEqual(caught.exception.errno, code)
            self.assertIsNone(caught.exception.filename)
            self.assertIsNone(caught.exception.__context__)
            self.assertNotIn("private-", str(caught.exception))
        self.assertEqual(self.calls, [])

    async def test_valid_zero_video_metadata_and_1024_character_caption_are_preserved(self):
        caption = "📌" * 1024
        sent = await self.bot.send_media_group(42, [bt.AlbumVideo("known-id", caption, 0, 0, 0)])
        self.assertEqual([msg.message_id for msg in sent], [10])
        self.assertEqual(self.calls, [{"chat_id": 42, "media": [
            {"type": "video", "media": "known-id", "caption": caption, "width": 0, "height": 0, "duration": 0},
        ]}])
