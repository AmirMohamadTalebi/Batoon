"""Synthetic typed upload receipts, not real provider uploads or media validation."""
import tempfile
import unittest
from email import policy
from email.parser import BytesParser
from pathlib import Path

import batoon as bt
import httpx

from test_offline_network import block_external_network


class TypedStickerUploadReceiptTests(unittest.IsolatedAsyncioTestCase):
    async def test_both_platforms_same_single_multipart_and_typed_reported_file(self):
        result = {"file_id": "synthetic-file-private", "file_unique_id": "synthetic-unique-private",
                  "file_size": 17, "file_path": "sticker/private.webp", "extra": "private-extra"}
        for platform in ("bale", "telegram"):
            for suffix, sticker_format in ((".WEBP", "static"), (".PNG", "static"),
                                           (".TGS", "animated"), (".WEBM", "video")):
                sent = []

                async def transport(req):
                    sent.append((req.method, req.url.host, req.url.path.rsplit("/", 1)[1],
                                 req.headers["content-type"], await req.aread()))
                    return httpx.Response(200, json={"ok": True, "result": result})

                with self.subTest(platform=platform, suffix=suffix), block_external_network():
                    with tempfile.TemporaryDirectory() as root:
                        path = Path(root) / f"synthetic{suffix}"
                        path.write_bytes(b"test-only bytes")
                        async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False,
                                                     follow_redirects=True) as http:
                            bot = bt.Bot("synthetic-token", platform=platform, http_client=http)
                            receipt = await bot.upload_sticker_file_info(42, path)
                        self.assertEqual(path.read_bytes(), b"test-only bytes")
                    self.assertIsInstance(receipt, bt.File)
                    self.assertEqual(receipt.file_id, result["file_id"])
                    self.assertEqual(receipt.file_unique_id, result["file_unique_id"])
                    self.assertEqual(receipt.file_size, 17)
                    self.assertEqual(receipt.file_path, result["file_path"])
                    self.assertEqual(receipt.raw, result)
                    for value in (result["file_id"], result["file_unique_id"], result["file_path"], result["extra"]):
                        self.assertNotIn(value, repr(receipt))
                    self.assertEqual(len(sent), 1)
                    method, host, remote, content_type, body = sent[0]
                    self.assertEqual((method, host, remote),
                                     ("POST", "tapi.bale.ai" if platform == "bale" else "api.telegram.org",
                                      "uploadStickerFile"))
                    self.assertTrue(content_type.startswith("multipart/form-data;"))
                    multipart = BytesParser(policy=policy.default).parsebytes(
                        f"Content-Type: {content_type}\r\n\r\n".encode() + body
                    )
                    parts = [(part.get_param("name", header="content-disposition"),
                              part.get_filename(), part.get_payload(decode=True)) for part in multipart.iter_parts()]
                    expected = [("user_id", None, b"42")]
                    if platform == "telegram":
                        expected.append(("sticker_format", None, sticker_format.encode()))
                    expected.append(("sticker", path.name, b"test-only bytes"))
                    self.assertEqual(parts, expected)

    async def test_optional_metadata_unknown_does_not_invent_or_reject_identity(self):
        pairs = (({}, None, None),
                 ({"file_size": 0, "file_path": "stickers/example.tgs"}, 0, "stickers/example.tgs"),
                 ({"file_size": -1, "file_path": "https://private.invalid/path"}, None, None),
                 ({"file_size": True, "file_path": "../private"}, None, None),
                 ({"file_size": "42", "file_path": 1}, None, None),
                 ({"file_size": 1.0, "file_path": "private\\path"}, None, None),
                 ({"file_size": None, "file_path": "private/./path"}, None, None),
                 ({"file_size": 2**52 - 1, "file_path": "private//path"}, 2**52 - 1, None),
                 ({"file_size": 2**52}, None, None),
                 ({"file_size": 2**60}, None, None),
                 ({"file_path": "/private/path"}, None, None),
                 ({"file_path": "private/\ud800"}, None, None))
        # getFile's legacy remote path validation allows colon-containing path
        # components but not actual absolute URLs with empty slash components.
        for fields, expected_size, expected_path in pairs:
            seen = []
            reply = {"file_id": "SyntheticId", "file_unique_id": "SyntheticUnique", **fields}

            def transport(req):
                seen.append(req.url.path.rsplit("/", 1)[1])
                # Keep surrogate-escaped JSON representable on HTTP mock wire.
                import json
                return httpx.Response(200, content=json.dumps({"ok": True, "result": reply}).encode())

            with self.subTest(fields=fields), tempfile.TemporaryDirectory() as root:
                path = Path(root) / "test.webp"
                path.write_bytes(b"tiny-test")
                async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False) as http:
                    receipt = await bt.Bot("synthetic-token", http_client=http).upload_sticker_file_info(42, path)
                self.assertEqual((receipt.file_size, receipt.file_path), (expected_size, expected_path))
                self.assertEqual(seen, ["uploadStickerFile"])
                self.assertEqual(receipt.raw, reply)

    async def test_malformed_receipt_is_response_error_after_one_upload_and_raw_method_unchanged(self):
        examples = (None, True, 42, [], "private-marker", {},
                    {"file_id": "id"}, {"file_unique_id": "unique"},
                    *({"file_id": x, "file_unique_id": "unique"} for x in (
                        "", " ", True, None, 42, "attach://private-marker",
                        "https://private.invalid/private-marker", "http://private-marker", "\ud800")),
                    *({"file_id": "id", "file_unique_id": x} for x in ("", " ", True, None, 42, "\ud800")))
        for platform in ("bale", "telegram"):
            for malformed in examples:
                requests = []

                def transport(req):
                    requests.append(req.url.path.rsplit("/", 1)[1])
                    import json
                    return httpx.Response(200, content=json.dumps({"ok": True, "result": malformed}).encode())

                with self.subTest(platform=platform, malformed=malformed), tempfile.TemporaryDirectory() as root:
                    path = Path(root) / "sample.webp"
                    path.write_bytes(b"tiny-test")
                    async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False) as http:
                        bot = bt.Bot("synthetic-token", http_client=http, platform=platform)
                        with self.assertRaises(bt.ResponseError) as caught:
                            await bot.upload_sticker_file_info(42, path)
                        self.assertEqual(requests, ["uploadStickerFile"])
                        self.assertNotIn("private-marker", str(caught.exception))
                        # A second explicit call to the original method remains
                        # caller-controlled; the typed helper itself never replays.
                        self.assertEqual(await bot.upload_sticker_file(42, path), malformed)
                        self.assertEqual(requests, ["uploadStickerFile", "uploadStickerFile"])

    async def test_error_and_redirect_no_extra_upload_or_metadata_request(self):
        for platform in ("bale", "telegram"):
            for status, body, kind in (
                (400, b'{"ok":false,"description":"private-marker"}', bt.APIError),
                (200, b'{"ok":true,"result":{"file_id":"one","file_id":"two","file_unique_id":"unique"}}', bt.ResponseError),
                (307, b'{"ok":true,"result":{"file_id":"id","file_unique_id":"unique"}}', bt.ResponseError),
            ):
                seen = []

                def transport(req):
                    seen.append(req.url.path.rsplit("/", 1)[-1])
                    return httpx.Response(status, content=body, headers={"Location": "https://example.invalid/private"})

                with self.subTest(platform=platform, status=status), tempfile.TemporaryDirectory() as root:
                    path = Path(root) / "test.png"
                    path.write_bytes(b"tiny-test")
                    async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False,
                                                 follow_redirects=True) as http:
                        bot = bt.Bot("synthetic-token", platform=platform, http_client=http)
                        with self.assertRaises(kind) as caught:
                            await bot.upload_sticker_file_info(42, path)
                        self.assertTrue(http.follow_redirects)
                    self.assertEqual(seen, ["uploadStickerFile"])
                    self.assertNotIn("private-marker", str(caught.exception))
                    self.assertNotIn("synthetic-token", str(caught.exception))

    async def test_preflight_matches_raw_upload(self):
        for platform in ("bale", "telegram"):
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: self.fail("unexpected IO")),
                                         trust_env=False) as http:
                bot = bt.Bot("synthetic-token", platform=platform, http_client=http)
                with tempfile.TemporaryDirectory() as root:
                    good = Path(root) / "test.webp"
                    good.write_bytes(b"tiny-test")
                    for owner, sticker, error in ((True, good, TypeError), (0, good, ValueError),
                                                  (-1, good, ValueError), (42, "file-id", TypeError),
                                                  (42, Path(root) / "bad.jpg", ValueError),
                                                  (42, Path(root) / "missing.webp", FileNotFoundError)):
                        for method in (bot.upload_sticker_file_info, bot.upload_sticker_file):
                            with self.subTest(platform=platform, method=method.__name__, error=error):
                                with self.assertRaises(error):
                                    await method(owner, sticker)

    async def test_new_helper_calls_raw_override_once_and_rejects_custom_receipt_without_hooks(self):
        seen = []

        class HostileDict(dict):
            def get(self, *args):
                raise AssertionError("new typed receipt must not call custom dict hooks")

        class HostileStr(str):
            def strip(self, *args):
                raise AssertionError("new typed receipt must not call custom string hooks")

        class HostileObject:
            @property
            def __class__(self):
                raise AssertionError("new typed receipt must not ask custom object class")

        class CustomBot(bt.Bot):
            async def upload_sticker_file(self, owner, sticker):
                seen.append((owner, sticker))
                return self.receipt

        http = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: self.fail("unexpected IO")),
                                 trust_env=False)
        self.addAsyncCleanup(http.aclose)
        bot = CustomBot("synthetic-token", http_client=http)
        try:
            path = Path("not-opened-by-override.webp")
            for receipt in (HostileDict(file_id="id", file_unique_id="unique"),
                            {"file_id": HostileStr("id"), "file_unique_id": "unique"},
                            HostileObject()):
                bot.receipt = receipt
                with self.assertRaises(bt.ResponseError):
                    await bot.upload_sticker_file_info(42, path)
            bot.receipt = {"file_id": "id", "file_unique_id": "unique", "file_path": HostileObject()}
            file = await bot.upload_sticker_file_info(42, path)
            self.assertIsNone(file.file_path)
            self.assertEqual(seen, [(42, path)] * 4)
        finally:
            await bot.aclose()

    async def test_get_file_keeps_legacy_adapter_shape_error_text_and_raw_identity(self):
        class LegacyID(str):
            pass

        class LegacyResult(dict):
            pass

        class CustomBot(bt.Bot):
            async def _private_request(self, method, params, **kwargs):
                self.seen.append((method, params))
                return self.receipt

        http = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: self.fail("unexpected IO")),
                                 trust_env=False)
        self.addAsyncCleanup(http.aclose)
        bot = CustomBot("synthetic-token", http_client=http)
        bot.seen = []
        try:
            receipt = LegacyResult(file_id=LegacyID("id"), file_unique_id=LegacyID("unique"),
                                   file_size=2**60, file_path=LegacyID("files/item"))
            bot.receipt = receipt
            file = await bot.get_file("id")
            self.assertIs(file.raw, receipt)
            self.assertEqual((file.file_id, file.file_unique_id, file.file_size, file.file_path),
                             ("id", "unique", 2**60, "files/item"))
            for value, message in ((True, "getFile did not return file metadata."),
                                   ({}, "getFile did not return the required file identifiers.")):
                bot.receipt = value
                with self.assertRaises(bt.ResponseError) as caught:
                    await bot.get_file("id")
                self.assertEqual(str(caught.exception), message)
            self.assertEqual(bot.seen, [("getFile", {"file_id": "id"})] * 3)
        finally:
            await bot.aclose()
