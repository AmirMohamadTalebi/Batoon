"""Deferred offline coverage of Telegram's distinct typed media-group size limit."""
from collections.abc import Sequence
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import httpx

import batoon as bt


class TelegramAlbumCountTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []

        def fake_api(request):
            body = json.loads(request.content)
            self.posts.append((request.url.host, body))
            result = [{"message_id": index + 1, "chat": {"id": 42}}
                      for index in range(len(body["media"]))]
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=self.http, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)

    async def test_invalid_sizes_fail_before_prepare_file_or_network(self):
        class MustNotIterate(Sequence):
            def __len__(self):
                return 11

            def __getitem__(self, index):
                raise AssertionError("invalid-sized sequence iterated")

        with patch("batoon.client._prepare_album", side_effect=AssertionError("unexpected album access")):
            for media in ([], [bt.AlbumPhoto(Path("never-open.jpg"))], [bt.AlbumPhoto("a")] * 11,
                          MustNotIterate()):
                with self.subTest(media_type=type(media)), self.assertRaisesRegex(ValueError, "2 to 10"):
                    await self.telegram.send_media_group(42, media)
        self.assertEqual(self.posts, [])

    async def test_deceptive_sequence_snapshot_is_bounded_and_checked(self):
        class Deceptive(Sequence):
            def __init__(self, actual):
                self.actual = actual
                self.reads = 0

            def __len__(self):
                return 2

            def __getitem__(self, index):
                if index >= self.actual:
                    raise IndexError(index)
                self.reads += 1
                if self.reads > 11:
                    raise AssertionError("read beyond bounded snapshot")
                return bt.AlbumPhoto("id")

        with patch("batoon.client._prepare_album", side_effect=AssertionError("unexpected album access")):
            for actual, expected_reads in ((1, 1), (3, 3), (100, 11)):
                media = Deceptive(actual)
                with self.assertRaisesRegex(ValueError, "size changed or does not match"):
                    await self.telegram.send_media_group(42, media)
                self.assertEqual(media.reads, expected_reads)
        self.assertEqual(self.posts, [])

    async def test_telegram_two_and_ten_bale_one(self):
        for size in (2, 10):
            sent = await self.telegram.send_media_group(42, [bt.AlbumPhoto("a")] * size)
            self.assertEqual(len(sent), size)
        sent = await self.bale.send_media_group(42, [bt.AlbumPhoto("a")])
        self.assertEqual(len(sent), 1)
        self.assertEqual([(host, len(body["media"])) for host, body in self.posts],
                         [("api.telegram.org", 2), ("api.telegram.org", 10), ("tapi.bale.ai", 1)])
