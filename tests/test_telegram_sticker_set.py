"""Offline ordinary Telegram sticker-set metadata lookup."""
from dataclasses import FrozenInstanceError
import json
import unittest

import httpx

import batoon as bt


def sticker(number: int) -> dict:
    return {"file_id": f"sample{number}", "file_unique_id": f"unique{number}",
            "type": "regular", "width": 128, "height": 256, "file_size": 42}


def pack() -> dict:
    return {"name": "ReportedPack", "title": "نمونه", "sticker_type": "regular",
            "stickers": [sticker(2), sticker(1)],
            "thumbnail": {"file_id": "thumb", "file_unique_id": "unique-thumb",
                          "width": 64, "height": 64}}


class TelegramStickerSetTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.requests = []
        self.result = pack()
        self.envelope = None

        async def fake(request):
            self.requests.append((request.url.host, request.url.path.rsplit("/", 1)[-1],
                                  json.loads(await request.aread())))
            envelope = self.envelope or {"ok": True, "result": self.result}
            return httpx.Response(200, content=json.dumps(envelope).encode())

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(fake), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)

    async def test_requested_and_reported_names_independent_and_order_preserved(self):
        result = await self.bot.get_sticker_set("example_pack")
        self.assertIsInstance(result, bt.TelegramStickerSet)
        self.assertEqual((result.name, result.title, result.sticker_type),
                         ("ReportedPack", "نمونه", "regular"))
        self.assertEqual(result.stickers, tuple(bt.Sticker.from_dict(s) for s in self.result["stickers"]))
        self.assertEqual(result.thumbnail, bt.PhotoSize.from_dict(self.result["thumbnail"]))
        self.assertEqual(self.requests,
                         [("api.telegram.org", "getStickerSet", {"name": "example_pack"})])
        self.result["stickers"].clear()
        self.assertEqual(len(result.stickers), 2)
        with self.assertRaises(FrozenInstanceError):
            result.name = "other"

    async def test_empty_stickers_future_type_and_optional_thumbnail(self):
        self.result = {"name": "pack", "title": "Title", "sticker_type": "future_type", "stickers": []}
        result = await self.bot.get_sticker_set("pack")
        self.assertEqual(result.sticker_type, "future_type")
        self.assertEqual(result.stickers, ())
        self.assertIsNone(result.thumbnail)
        self.result["thumbnail"] = {"width": 42}
        self.assertIsNone((await self.bot.get_sticker_set("pack")).thumbnail)

    async def test_bale_and_invalid_names_no_io(self):
        with self.assertRaisesRegex(ValueError, "only for Telegram"):
            await self.bale.get_sticker_set("example_pack")
        for value in ("", "  ", "x" * 257, "\ud800", None, 42):
            with self.subTest(type=type(value)):
                with self.assertRaises((TypeError, ValueError)):
                    await self.bot.get_sticker_set(value)
        self.assertEqual(self.requests, [])

    async def test_required_metadata_invalid_whole_result(self):
        for result in ([], {}, {**pack(), "title": ""}, {**pack(), "name": 1},
                       {**pack(), "sticker_type": "\ud800"}, {**pack(), "stickers": {}},
                       {**pack(), "stickers": [sticker(1), {"width": 42}]},
                       {**pack(), "stickers": [{**sticker(1), "width": True}]},
                       {**pack(), "stickers": [{**sticker(1), "type": ""}]}):
            self.result = result
            before = len(self.requests)
            with self.assertRaisesRegex(bt.ResponseError, "getStickerSet"):
                await self.bot.get_sticker_set("example_pack")
            self.assertEqual(len(self.requests), before + 1)

    async def test_provider_error_propagates_no_retry(self):
        self.envelope = {"ok": False, "error_code": 400, "description": "synthetic rejection"}
        with self.assertRaises(bt.APIError):
            await self.bot.get_sticker_set("example_pack")
        self.assertEqual(len(self.requests), 1)
