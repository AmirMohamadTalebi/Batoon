"""Outer Bale sticker-pack transport tests; InputSticker samples are synthetic only."""
import json
import tempfile
import unittest
from collections import UserDict
from email import policy
from email.parser import BytesParser
from pathlib import Path

import httpx

import batoon as bt


class StickerPackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.response = {"ok": True, "result": True}
        self.status_code = 200

        async def handle(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.method, "POST")
            self.calls.append((
                request.url.path.rsplit("/", 1)[-1],
                request.headers["content-type"],
                await request.aread(),
            ))
            return httpx.Response(self.status_code, json=self.response)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        self.addAsyncCleanup(client.aclose)
        self.bot = bt.Bot("synthetic-token", http_client=client)

    async def test_upload_is_owner_scoped_multipart_and_returns_raw_result(self):
        # No assertion about field names in the real uploadStickerFile result.
        self.response["result"] = {"synthetic": ["uploaded"]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "example.WEBP"
            path.write_bytes(b"synthetic bytes")
            result = await self.bot.upload_sticker_file(42, path)
        self.assertEqual(result, self.response["result"])
        self.assertEqual(len(self.calls), 1)
        method, content_type, body = self.calls[0]
        self.assertEqual(method, "uploadStickerFile")
        self.assertTrue(content_type.startswith("multipart/form-data;"))
        multipart = BytesParser(policy=policy.default).parsebytes(
            f"Content-Type: {content_type}\r\n\r\n".encode() + body
        )
        self.assertEqual([
            (
                part.get_param("name", header="content-disposition"),
                part.get_filename(), part.get_payload(decode=True),
            )
            for part in multipart.iter_parts()
        ], [("user_id", None, b"42"), ("sticker", "example.WEBP", b"synthetic bytes")])

    async def test_upload_preserves_nonobject_result_without_a_guessed_model(self):
        self.response["result"] = "synthetic result string"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "example.tgs"
            path.write_bytes(b"synthetic bytes")
            self.assertEqual(await self.bot.upload_sticker_file(42, path), "synthetic result string")

    async def test_create_uses_singular_wire_field_with_array_in_order(self):
        raw = [
            UserDict({"synthetic_field": {"keep": [1, True, "آ"]}}),
            {"another_synthetic_field": 2},
        ]
        self.assertIs(await self.bot.create_new_sticker_set(42, "Pack_1", "نام بسته", raw), True)
        self.assertEqual(len(self.calls), 1)
        method, content_type, body = self.calls[0]
        self.assertEqual((method, content_type), ("createNewStickerSet", "application/json"))
        self.assertEqual(json.loads(body), {
            "user_id": 42, "name": "Pack_1", "title": "نام بسته",
            "sticker": [{"synthetic_field": {"keep": [1, True, "آ"]}}, {"another_synthetic_field": 2}],
        })
        self.assertEqual(raw[0]["synthetic_field"]["keep"], [1, True, "آ"])

    async def test_create_allows_documented_upper_bounds(self):
        mock_objects = [{"synthetic": n} for n in range(50)]
        name = "a" * 64
        title = "آ" * 64
        await self.bot.create_new_sticker_set(42, name, title, tuple(mock_objects))
        self.assertEqual(json.loads(self.calls[0][2]), {
            "user_id": 42, "name": name, "title": title, "sticker": mock_objects,
        })

    async def test_add_sends_one_raw_object_and_preserves_bool_result(self):
        raw = {"synthetic_value": [{"example": "آ"}]}
        self.response["result"] = False
        self.assertIs(await self.bot.add_sticker_to_set(42, "Existing_1", raw), False)
        self.assertEqual(len(self.calls), 1)
        method, content_type, body = self.calls[0]
        self.assertEqual((method, content_type), ("addStickerToSet", "application/json"))
        self.assertEqual(json.loads(body), {"user_id": 42, "name": "Existing_1", "sticker": raw})

    async def test_invalid_upload_inputs_do_not_touch_transport(self):
        for sticker in ("STICKER_FILE_ID", "https://example.com/image.webp"):
            with self.subTest(sticker=sticker), self.assertRaisesRegex(TypeError, "pathlib.Path"):
                await self.bot.upload_sticker_file(42, sticker)
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "extension"):
                await self.bot.upload_sticker_file(42, Path(directory) / "wrong.jpg")
            with self.assertRaises(FileNotFoundError):
                await self.bot.upload_sticker_file(42, Path(directory) / "missing.webp")
            with self.assertRaisesRegex(TypeError, "user_id"):
                await self.bot.upload_sticker_file(True, Path(directory) / "example.webp")
        self.assertEqual(self.calls, [])

    async def test_create_rejects_unverified_outer_data_before_transport(self):
        mock = [{"synthetic": True}]
        for name in ("", "a" * 65, "_name", "0name", "non-ascii-آ", "a/b"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "name"):
                await self.bot.create_new_sticker_set(42, name, "t", mock)
        for title in ("", "آ" * 65):
            with self.subTest(title=title), self.assertRaisesRegex(ValueError, "title"):
                await self.bot.create_new_sticker_set(42, "Pack", title, mock)
        for stickers in ([], [*mock] * 51):
            with self.assertRaisesRegex(ValueError, "stickers"):
                await self.bot.create_new_sticker_set(42, "Pack", "t", stickers)
        for stickers in ({"not": "an array"}, "FILE_ID", ["FILE_ID"]):
            with self.assertRaisesRegex(TypeError, "InputSticker"):
                await self.bot.create_new_sticker_set(42, "Pack", "t", stickers)
        self.assertEqual(self.calls, [])

    async def test_add_rejects_empty_nonobjects_and_nonstring_keys(self):
        with self.assertRaisesRegex(ValueError, "must not be empty"):
            await self.bot.add_sticker_to_set(42, "Pack", {})
        for sticker in ("FILE_ID", [{}], {5: "not a string key"}):
            with self.subTest(sticker=sticker), self.assertRaisesRegex(TypeError, "InputSticker"):
                await self.bot.add_sticker_to_set(42, "Pack", sticker)
        with self.assertRaisesRegex(TypeError, "user_id"):
            await self.bot.add_sticker_to_set("42", "Pack", {"synthetic": True})
        self.assertEqual(self.calls, [])

    async def test_pack_methods_validate_documented_boolean_and_propagate_api_errors(self):
        mock = {"synthetic": True}
        self.response["result"] = 1
        with self.assertRaisesRegex(bt.ResponseError, "createNewStickerSet"):
            await self.bot.create_new_sticker_set(42, "Pack", "t", [mock])
        with self.assertRaisesRegex(bt.ResponseError, "addStickerToSet"):
            await self.bot.add_sticker_to_set(42, "Pack", mock)
        self.status_code = 403
        self.response = {"ok": False, "error_code": 403, "description": "Synthetic permission error"}
        with self.assertRaises(bt.APIError) as caught:
            await self.bot.add_sticker_to_set(42, "Pack", mock)
        self.assertEqual(caught.exception.error_code, 403)
        self.assertEqual(len(self.calls), 3)
