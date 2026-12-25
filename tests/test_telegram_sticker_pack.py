"""Deferred offline coverage of Telegram-specific sticker-pack wire fields."""
from email.parser import BytesParser
from email.policy import default
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import httpx

import batoon as bt


class TelegramStickerPackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []

        async def fake_api(request):
            method = request.url.path.rsplit("/", 1)[-1]
            content = await request.aread()
            if request.headers["Content-Type"].startswith("multipart/form-data;"):
                multipart = BytesParser(policy=default).parsebytes(
                    f"Content-Type: {request.headers['Content-Type']}\r\n\r\n".encode() + content
                )
                body = {part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
                        for part in multipart.iter_parts()}
                result = {"file_id": "synthetic-upload"}
            else:
                body = json.loads(content)
                result = True
            self.posts.append((request.url.host, method, body))
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)

    async def test_sticker_upload_format_inferred_from_supported_suffix_only(self):
        with TemporaryDirectory() as directory:
            for suffix in (".WEBP", ".png", ".TGS", ".webm"):
                path = Path(directory) / ("sample" + suffix)
                path.write_bytes(b"synthetic content, intentionally not a real sticker")
                uploaded = await self.telegram.upload_sticker_file(42, path)
                self.assertEqual(uploaded["file_id"], "synthetic-upload")
            await self.bale.upload_sticker_file(42, path)
        self.assertEqual([(host, method, body.get("sticker_format")) for host, method, body in self.posts],
                         [("api.telegram.org", "uploadStickerFile", format_value)
                          for format_value in (b"static", b"static", b"animated", b"video")]
                         + [("tapi.bale.ai", "uploadStickerFile", None)])
        for _, _, body in self.posts:
            self.assertEqual(body["user_id"], b"42")
            self.assertEqual(body["sticker"], b"synthetic content, intentionally not a real sticker")

    async def test_create_maps_plural_and_add_keeps_one_input_without_mutation(self):
        raw = {"sticker": "telegram-file-id", "format": "animated", "emoji_list": ["🙂"],
               "keywords": ["demo"]}
        expected_raw = {**raw, "emoji_list": list(raw["emoji_list"]), "keywords": list(raw["keywords"])}
        self.assertIs(await self.telegram.create_new_sticker_set(42, "Demo_by_MyBot", "Demo", [raw]), True)
        self.assertIs(await self.telegram.add_sticker_to_set(42, "Demo_by_MyBot", raw), True)
        self.assertEqual(raw, expected_raw)
        self.assertEqual(self.posts, [
            ("api.telegram.org", "createNewStickerSet",
             {"user_id": 42, "name": "Demo_by_MyBot", "title": "Demo", "stickers": [expected_raw]}),
            ("api.telegram.org", "addStickerToSet",
             {"user_id": 42, "name": "Demo_by_MyBot", "sticker": expected_raw}),
        ])
        await self.bale.create_new_sticker_set(42, "Pack", "Demo", [{"opaque": 1}])
        await self.bale.add_sticker_to_set(42, "Pack", {"opaque": 1})
        await self.telegram.call("createNewStickerSet", user_id=42, name="raw", title="Raw", sticker=[{}])
        self.assertEqual(self.posts[2:], [
            ("tapi.bale.ai", "createNewStickerSet",
             {"user_id": 42, "name": "Pack", "title": "Demo", "sticker": [{"opaque": 1}]}),
            ("tapi.bale.ai", "addStickerToSet", {"user_id": 42, "name": "Pack", "sticker": {"opaque": 1}}),
            ("api.telegram.org", "createNewStickerSet",
             {"user_id": 42, "name": "raw", "title": "Raw", "sticker": [{}]}),
        ])

    async def test_missing_mandatory_input_sticker_fields_fail_before_io(self):
        valid = {"sticker": "file-id", "format": "static", "emoji_list": ["🙂"]}
        for raw in (
            {key: value for key, value in valid.items() if key != "format"},
            {key: value for key, value in valid.items() if key != "sticker"},
            {key: value for key, value in valid.items() if key != "emoji_list"},
            {**valid, "format": "unknown"}, {**valid, "emoji_list": []},
            {**valid, "emoji_list": ["🙂"] * 21}, {**valid, "emoji_list": [True]},
            {**valid, "sticker": "attach://missing"},
            {**valid, "format": "animated", "sticker": "https://example.invalid/a.tgs"},
        ):
            with self.subTest(raw=raw):
                with self.assertRaises((TypeError, ValueError)):
                    await self.telegram.create_new_sticker_set(42, "Demo_by_Bot", "Demo", [raw])
                with self.assertRaises((TypeError, ValueError)):
                    await self.telegram.add_sticker_to_set(42, "Demo_by_Bot", raw)
        for name in ("Demo", "Demo__by_Bot", "Demo_by_"):
            with self.assertRaisesRegex(ValueError, "name"):
                await self.telegram.create_new_sticker_set(42, name, "Demo", [valid])
        self.assertEqual(self.posts, [])
