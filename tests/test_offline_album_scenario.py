"""Synthetic ordinary native album fixtures; no media decoding or live requests."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import batoon as bt
from test_offline_network import block_external_network


def fixture_fields(entries, **extra):
    return {"chat_id": "42", "media": json.dumps(entries, ensure_ascii=False), **extra}


def photo_entries():
    return [{"type": "photo", "media": "attach://media_0"},
            {"type": "photo", "media": "attach://media_1"}]


def receipt(count):
    return {"ok": True, "result": [
        {"message_id": i, "date": 1, "chat": {"id": 42, "type": "private"}}
        for i in range(1, count + 1)
    ]}


class OfflineAlbumScenarioTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())
        self.directory = self.enterContext(TemporaryDirectory())
        p = Path(self.directory)
        (p / "a").mkdir()
        (p / "b").mkdir()
        self.one, self.two, self.thumb = p / "a" / "image", p / "b" / "image", p / "thumb.jpg"
        self.one.write_bytes(b"synthetic one")
        self.two.write_bytes(b"synthetic two")
        self.thumb.write_bytes(b"synthetic thumbnail")

    async def test_mixed_photo_video_thumbnail_and_id_both_platforms(self):
        entries = [
            {"type": "photo", "media": "attach://media_0", "caption": "عکس 😀"},
            {"type": "video", "media": "attach://media_1", "width": 100,
             "height": 200, "duration": 4, "thumbnail": "attach://thumb_1"},
            {"type": "photo", "media": "saved-id"},
        ]
        for platform in ("bale", "telegram"):
            extra = ({"reply_to_message_id": "4"} if platform == "bale"
                     else {"reply_parameters": '{"message_id": 4}'})
            fields = fixture_fields(entries, **extra)
            files = {"media_0": ("image", b"synthetic one"),
                     "media_1": ("image", b"synthetic two"),
                     "thumb_1": ("thumb.jpg", b"synthetic thumbnail")}
            response = receipt(3)
            scenario = bt.OfflineBotScenario(platform=platform)
            self.assertIs(scenario.expect_album_upload(fields, files=files, response=response), scenario)
            scenario.expect("getUpdates", {"limit": 1}, result=[])
            fields.clear()
            files.clear()
            response["result"].clear()
            async with scenario.bot() as bot:
                result = await bot.send_media_group(42, [
                    bt.AlbumPhoto(self.one, "عکس 😀"),
                    bt.AlbumVideo(self.two, width=100, height=200, duration=4, thumbnail=self.thumb),
                    bt.AlbumPhoto("saved-id"),
                ], reply_to_message_id=4)
                self.assertEqual([x.message_id for x in result], [1, 2, 3])
                self.assertEqual(await bot.get_updates(limit=1), [])
            self.assertEqual((scenario.matched_count, scenario.remaining_count), (2, 0))

    async def test_mismatch_is_sticky_and_does_not_consume_step(self):
        fields = fixture_fields(photo_entries())
        items = [bt.AlbumPhoto(self.one), bt.AlbumPhoto(self.two)]
        for files in (
            {"media_0": ("image", b"expected different"), "media_1": ("image", b"synthetic two")},
            {"media_0": ("different.jpg", b"synthetic one"), "media_1": ("image", b"synthetic two")},
        ):
            scenario = bt.OfflineBotScenario().expect_album_upload(fields, files=files, response=receipt(2))
            with self.assertRaisesRegex(AssertionError, "upload fields or file differ"):
                async with scenario.bot() as bot:
                    with self.assertRaisesRegex(AssertionError, "upload fields or file differ"):
                        await bot.send_media_group(42, items)
            self.assertEqual((scenario.matched_count, scenario.remaining_count), (0, 1))

    async def test_api_error_and_following_json_step(self):
        scenario = bt.OfflineBotScenario().expect_album_upload(
            fixture_fields(photo_entries()),
            files={"media_0": ("image", b"synthetic one"), "media_1": ("image", b"synthetic two")},
            response={"ok": False, "error_code": 400, "description": "synthetic failure"},
            status_code=400,
        ).expect("getUpdates", {"limit": 1}, result=[])
        async with scenario.bot() as bot:
            with self.assertRaises(bt.APIError):
                await bot.send_media_group(42, [bt.AlbumPhoto(self.one), bt.AlbumPhoto(self.two)])
            self.assertEqual(await bot.get_updates(limit=1), [])
        self.assertEqual(scenario.matched_count, 2)

    def test_fixture_order_shape_and_bounded_bytes(self):
        fields = fixture_fields(photo_entries())
        files = {"media_0": ("image", b"synthetic one"), "media_1": ("image", b"synthetic two")}
        scenario = bt.OfflineBotScenario()
        wrong = [
            (fields, dict(reversed(files.items()))),
            (fields, {"media_0": ("image", b"synthetic one")}),
            (fields, {"media_0": ("image", b"x" * (512 * 1024 + 1)), "media_1": ("image", b"two")}),
            (fields, {"media_0": ("image", b"x" * (512 * 1024)), "media_1": ("image", b"x" * (512 * 1024))}),
            (fixture_fields([{"type": "document", "media": "attach://media_0"}, photo_entries()[1]]), files),
            (fixture_fields([photo_entries()[0]]), files),
            (fixture_fields(photo_entries() * 6), files),
            (fixture_fields(photo_entries(), caption="unused"), files),
            (fixture_fields([{"type": "photo", "media": "attach://media_1"}, photo_entries()[1]]), files),
            (fixture_fields([{"type": "photo", "media": "saved-id"}, {"type": "photo", "media": "other-id"}]), {}),
        ]
        for fields_, files_ in wrong:
            with self.subTest(fields=fields_.keys(), file_count=len(files_)), self.assertRaises(ValueError):
                scenario.expect_album_upload(fields_, files=files_, response=receipt(2))
            self.assertEqual(scenario.remaining_count, 0)
        scenario.expect_album_upload(fields, files=files, response=receipt(2))
        self.assertEqual(scenario.remaining_count, 1)

    async def test_native_json_only_album_remains_supported(self):
        entries = [{"type": "photo", "media": "first-id"}, {"type": "photo", "media": "second-id"}]
        scenario = bt.OfflineBotScenario().expect("sendMediaGroup", {"chat_id": 42, "media": entries},
                                                  result=receipt(2)["result"])
        async with scenario.bot() as bot:
            self.assertEqual(len(await bot.send_media_group(42, [
                bt.AlbumPhoto("first-id"), bt.AlbumPhoto("second-id"),
            ])), 2)
