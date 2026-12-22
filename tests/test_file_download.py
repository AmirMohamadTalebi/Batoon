"""Offline tests of the complete-file contract; no real token or network."""
import asyncio
import gzip
import json
import tempfile
import unittest
from pathlib import Path

import httpx

import batoon as bt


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
