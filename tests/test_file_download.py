"""Offline tests of the complete-file contract; no real token or network."""
import asyncio
from contextlib import chdir
import gzip
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

import batoon as bt
from test_offline_network import block_external_network


class CompleteDownloadTests(unittest.IsolatedAsyncioTestCase):
    def client(self, response):
        def transport(request):
            if request.method == "POST":
                self.assertTrue(request.url.path.endswith("/getFile"))
                return httpx.Response(200, json={"ok": True, "result": {"file_path": "demo.bin"}})
            self.assertEqual(request.method, "GET")
            self.assertNotIn("range", request.headers)
            return response

        return httpx.AsyncClient(transport=httpx.MockTransport(transport))

    async def test_documented_download_handler_asks_to_resend_and_processes_next_file(self):
        guide = Path(__file__).resolve().parents[1] / "docs" / "media.md"
        section = guide.read_text(encoding="utf-8").split("## دانلود مستقیم از پیام", 1)[1]
        source = re.search(r"^```python[ \t]*\n(.*?)^```[ \t]*$", section, re.M | re.S)
        self.assertIsNotNone(source, "The direct-download section needs a runnable example.")
        replies = []

        def transport(request):
            if request.method == "GET":
                if request.url.path.endswith("/missing.bin"):
                    return httpx.Response(404)
                self.assertTrue(request.url.path.endswith("/good.bin"))
                return httpx.Response(200, content=b"synthetic")
            data = json.loads(request.content)
            if request.url.path.endswith("/getFile"):
                result = {"file_path": f"files/{data['file_id']}.bin"}
            else:
                self.assertTrue(request.url.path.endswith("/sendMessage"))
                replies.append(data["text"])
                result = {"message_id": 10, "chat": {"id": 42}, "text": data["text"]}
            return httpx.Response(200, json={"ok": True, "result": result})

        with tempfile.TemporaryDirectory() as root, chdir(root), block_external_network():
            async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False) as http:
                bot = bt.Bot("SYNTHETIC_ONLY", http_client=http)
                namespace = {"__name__": "__main__"}
                with patch.object(bt, "run_polling") as poll, patch.object(bt, "Bot", return_value=bot), \
                     patch.dict("os.environ", {"BALE_BOT_TOKEN": "SYNTHETIC_ONLY"}, clear=True):
                    exec(compile(source[1], str(guide), "exec"), namespace)
                router = namespace["router"]
                poll.assert_called_once_with(bot, router)

                for uid, file_id in ((1, "missing"), (2, "good")):
                    await router.dispatch(bot, {"update_id": uid, "message": {
                        "message_id": uid, "chat": {"id": 42, "type": "private"},
                        "document": {"file_id": file_id, "file_unique_id": "synthetic"},
                    }})
                self.assertEqual(replies, [
                    "فایل در دسترس نیست. لطفاً دوباره بفرستید.", "ذخیره شد: 42_2.bin",
                ])
                self.assertEqual(list(Path("downloads").iterdir()), [Path("downloads/42_2.bin")])
                self.assertEqual(Path("downloads/42_2.bin").read_bytes(), b"synthetic")

    async def test_documented_photo_download_ignores_malformed_variants_and_keeps_working(self):
        guide = Path(__file__).resolve().parents[1] / "docs" / "media.md"
        section = guide.read_text(encoding="utf-8").split("## دانلود مستقیم از پیام", 1)[1]
        source = re.search(r"^```python[ \t]*\n(.*?)^```[ \t]*$", section, re.M | re.S)
        self.assertIsNotNone(source)
        requests = []

        def transport(req):
            if req.method == "GET":
                requests.append(("GET", req.url.path.rsplit("/", 1)[-1]))
                return httpx.Response(200, content=b"synthetic-photo")
            data = json.loads(req.content)
            method = req.url.path.rsplit("/", 1)[-1]
            if method == "getFile":
                requests.append((method, data["file_id"]))
                result = {"file_path": f"photos/{data['file_id']}.jpg"}
            else:
                self.assertEqual(method, "sendMessage")
                requests.append((method, data["text"]))
                result = {"message_id": 99, "chat": {"id": 42}}
            return httpx.Response(200, json={"ok": True, "result": result})

        small = {"file_id": "small", "file_unique_id": "one", "width": 20, "height": 20, "file_size": 0}
        large = {"file_id": "large", "file_unique_id": "two", "width": 40, "height": 40, "file_size": -1}
        tie = dict(large, file_id="tied", file_unique_id="three", file_size=300)
        missing_id = {"file_id": "unusable", "width": 100, "height": 100}
        bad_width = dict(large, file_id="bad-width", width=None)
        bool_height = dict(large, file_id="boolean-height", height=True)
        negative_height = dict(large, file_id="negative-height", height=-1)
        malformed = [None, missing_id, bad_width, bool_height, negative_height]
        mixed = [small, *malformed, large, tie]

        with tempfile.TemporaryDirectory() as root, chdir(root), block_external_network():
            async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False) as http:
                bot = bt.Bot("SYNTHETIC_ONLY", http_client=http)
                namespace = {"__name__": "__main__"}
                with patch.object(bt, "run_polling") as poll, patch.object(bt, "Bot", return_value=bot), \
                     patch.dict("os.environ", {"BALE_BOT_TOKEN": "SYNTHETIC_ONLY"}, clear=True):
                    exec(compile(source[1], str(guide), "exec"), namespace)
                router = namespace["router"]
                poll.assert_called_once_with(bot, router)

                for uid, photos in enumerate((mixed, malformed, None, large, [], [small]), start=1):
                    raw = {"message_id": uid, "chat": {"id": 42, "type": "private"}, "photo": photos}
                    model = bt.Message.from_dict(bot, raw)
                    self.assertIs(model.raw["photo"], photos)
                    ids = [size.file_id for size in model.photo]
                    self.assertEqual(ids, {1: ["small", "large", "tied"], 6: ["small"]}.get(uid, []))
                    self.assertEqual(bt.filters.photo.matches(model), bool(ids))
                    self.assertEqual(bt.filters.photo(min_width=35).matches(model), uid == 1)
                    self.assertEqual(bt.filters.photo(max_size=0).matches(model), uid == 6)
                    if uid == 1:
                        self.assertEqual(model.best_photo.file_id, "large")
                        self.assertIsNone(model.best_photo.file_size)
                        self.assertEqual(model.raw["photo"][-2]["file_size"], -1)
                    if not ids:
                        self.assertIsNone(model.best_photo)
                        with self.assertRaisesRegex(ValueError, "no photo"):
                            await model.download_photo("must-not-create.jpg")
                    await router.dispatch(bot, {"update_id": uid, "message": raw})

                self.assertEqual(requests, [
                    ("getFile", "large"), ("GET", "large.jpg"), ("sendMessage", "ذخیره شد: 42_1.jpg"),
                    ("getFile", "small"), ("GET", "small.jpg"), ("sendMessage", "ذخیره شد: 42_6.jpg"),
                ])
                self.assertEqual(sorted(path.name for path in Path("downloads").iterdir()), [
                    "42_1.jpg", "42_6.jpg",
                ])
                for path in Path("downloads").iterdir():
                    self.assertEqual(path.read_bytes(), b"synthetic-photo")

    def test_photosize_invalid_optional_size_is_unknown_and_filter_does_not_match_it(self):
        required = {"file_id": "photo", "file_unique_id": "unique", "width": 40, "height": 40}
        with patch.object(bt.Bot, "__init__", return_value=None):
            bot = bt.Bot("SYNTHETIC")
        for optional, expected in (
            ({}, None), ({"file_size": -1}, None), ({"file_size": True}, None),
            ({"file_size": "0"}, None), ({"file_size": 1.5}, None),
            ({"file_size": 0}, 0), ({"file_size": 10}, 10),
        ):
            data = {**required, **optional}
            raw = {"message_id": 1, "chat": {"id": 42}, "photo": [data]}
            model = bt.Message.from_dict(bot, raw)
            self.assertEqual(bt.PhotoSize.from_dict(data).file_size, expected)
            self.assertEqual(model.best_photo.file_size, expected)
            self.assertTrue(bt.filters.photo.matches(model))
            self.assertEqual(bt.filters.photo(max_size=10).matches(model), expected is not None)
            self.assertEqual(model.raw["photo"][0], {**required, **optional})

    async def test_incomplete_success_status_never_publishes_file(self):
        # 206 carries part of a real representation, not the whole file.
        for response in (httpx.Response(206, content=b"abc", headers={"Content-Range": "bytes 0-2/8"}),
                         httpx.Response(204), httpx.Response(205)):
            with self.subTest(status=response.status_code), tempfile.TemporaryDirectory() as root:
                target = Path(root) / "result.bin"
                async with self.client(response) as http:
                    with self.assertRaisesRegex(bt.ResponseError, str(response.status_code)):
                        await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", target)
                self.assertEqual(list(Path(root).iterdir()), [])

    async def test_200_preserves_zero_byte_and_nonempty_files(self):
        for content in (b"", b"complete"):
            with self.subTest(content=content), tempfile.TemporaryDirectory() as root:
                target = Path(root) / "result.bin"
                async with self.client(httpx.Response(200, content=content)) as http:
                    saved = await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", target)
                self.assertEqual(saved, target)
                self.assertEqual(target.read_bytes(), content)
                self.assertEqual(list(Path(root).iterdir()), [target])

    async def test_200_length_checked_only_when_comparable(self):
        class Chunks(httpx.AsyncByteStream):
            def __init__(self, data):
                self.data = data

            async def __aiter__(self):
                yield self.data

        for headers, content in (({}, b"a"),
                                 ({"Content-Length": "8"}, b"abc"),
                                 ({"Content-Length": "2"}, b"abc"),
                                 ({"Content-Length": "003"}, b"abc"),
                                 ({"Content-Encoding": "gzip"}, gzip.compress(b"abc"))):
            # For gzip, Content-Length is the size of encoded bytes.
            if "Content-Encoding" in headers:
                headers["Content-Length"] = str(len(content))
            response = httpx.Response(200, headers=headers, stream=Chunks(content))
            with self.subTest(headers=headers), tempfile.TemporaryDirectory() as root:
                target = Path(root) / "result.bin"
                async with self.client(response) as http:
                    bot = bt.Bot("SYNTHETIC", http_client=http)
                    if headers.get("Content-Length") in {"2", "8"}:
                        with self.assertRaisesRegex(bt.ResponseError, "Content-Length"):
                            await bot.download_file("demo", target)
                        self.assertEqual(list(Path(root).iterdir()), [])
                    else:
                        saved = await bot.download_file("demo", target)
                        self.assertEqual(saved.read_bytes(), b"a" if not headers else b"abc")

    async def test_existing_destination_preserved_without_request(self):
        def no_request(request):
            self.fail("must not contact the API for an existing file")

        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "result.bin"
            target.write_bytes(b"existing")
            async with httpx.AsyncClient(transport=httpx.MockTransport(no_request)) as http:
                with self.assertRaises(FileExistsError):
                    await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", target)
            self.assertEqual(target.read_bytes(), b"existing")
            self.assertEqual(list(Path(root).iterdir()), [target])

    async def test_cancellation_closes_stream_and_removes_partial_file(self):
        first_chunk_consumed = asyncio.Event()

        class PausedStream(httpx.AsyncByteStream):
            def __init__(self):
                self.closed = False

            async def __aiter__(self):
                yield b"first chunk"
                first_chunk_consumed.set()
                await asyncio.Event().wait()

            async def aclose(self):
                self.closed = True

        stream = PausedStream()
        with tempfile.TemporaryDirectory() as root:
            async with self.client(httpx.Response(200, stream=stream)) as http:
                target = Path(root) / "result.bin"
                task = asyncio.create_task(bt.Bot("SYNTHETIC", http_client=http).download_file("demo", target))
                try:
                    await asyncio.wait_for(first_chunk_consumed.wait(), timeout=2)
                    self.assertFalse(target.exists())
                finally:
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
            self.assertTrue(stream.closed)
            self.assertEqual(list(Path(root).iterdir()), [])

    async def test_malformed_unicode_metadata_rejected_before_get_or_destination_creation(self):
        requests = []
        def serve(req):
            requests.append(req.method)
            self.assertEqual(req.method, "POST")
            payload = {"ok": True, "result": {"file_path": "documents/private-marker\ud800.txt"}}
            return httpx.Response(200, content=json.dumps(payload).encode("ascii"),
                                  headers={"Content-Type": "application/json"})

        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "new-directory" / "saved.txt"
            async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as http:
                with self.assertRaises(bt.ResponseError) as caught:
                    await bt.Bot("TEST", http_client=http).download_file("demo", target)
            self.assertEqual(requests, ["POST"])
            self.assertNotIn("private-marker", str(caught.exception))
            self.assertEqual(list(Path(root).iterdir()), [])

    async def test_persian_path_with_space_encodes_and_downloads_unchanged(self):
        requests = []
        def serve(req):
            requests.append(req.method)
            if req.method == "POST":
                return httpx.Response(200, json={"ok": True, "result": {"file_path": "documents/سلام ۱.txt"}})
            self.assertEqual(req.url.raw_path,
                             b"/file/botTEST/documents/%D8%B3%D9%84%D8%A7%D9%85%20%DB%B1.txt")
            return httpx.Response(200, content=b"example")

        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "saved.txt"
            async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as http:
                saved = await bt.Bot("TEST", http_client=http).download_file("demo", target, max_size=7)
            self.assertEqual(saved, target)
            self.assertEqual(saved.read_bytes(), b"example")
            self.assertEqual(requests, ["POST", "GET"])
