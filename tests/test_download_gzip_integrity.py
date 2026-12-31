"""Wire tests with matching HTTP sizes so gzip's own integrity is exercised."""
import gzip
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
import zlib

import httpx

import batoon as bt
from batoon.client import _file_download_chunks
from test_offline_network import block_external_network


class _RawChunks(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks
        self.closed = False
        self.read_count = 0

    async def __aiter__(self):
        for chunk in self.chunks:
            self.read_count += 1
            yield chunk

    async def aclose(self):
        self.closed = True


class DownloadGzipIntegrityTests(unittest.IsolatedAsyncioTestCase):
    def client(self, response):
        def serve(request):
            if request.method == "POST":
                self.assertTrue(request.url.path.endswith("/getFile"))
                return httpx.Response(200, json={"ok": True, "result": {"file_path": "private-wire.bin"}})
            self.assertEqual(request.headers["Accept-Encoding"], "identity")
            return response

        return httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False)

    async def check(self, body, chunks, encoding, *, plain=None, size=None):
        stream = _RawChunks(chunks)
        response = httpx.Response(200, stream=stream, headers={
            "Content-Encoding": encoding, "Content-Length": str(len(body)),
        })
        with tempfile.TemporaryDirectory() as root, block_external_network():
            target = Path(root) / "file.bin"
            async with self.client(response) as http:
                bot = bt.Bot("PRIVATE-TEST-TOKEN", http_client=http)
                if plain is None:
                    with self.assertRaisesRegex(bt.ResponseError, "incomplete gzip response") as caught:
                        await bot.download_file("demo", target)
                    self.assertNotIn("PRIVATE-TEST-TOKEN", str(caught.exception))
                    self.assertNotIn("private-wire.bin", str(caught.exception))
                    self.assertIsNone(caught.exception.__context__)
                    self.assertIsNone(caught.exception.__cause__)
                    self.assertEqual(list(Path(root).iterdir()), [])
                else:
                    self.assertEqual(await bot.download_file("demo", target, max_size=size), target)
                    self.assertEqual(target.read_bytes(), plain)
                    self.assertEqual(list(Path(root).iterdir()), [target])
        self.assertTrue(stream.closed)

    async def test_valid_empty_and_multiple_members_across_one_byte_raw_boundaries(self):
        first, last = b"first" * 100, b"last" * 100
        wire = gzip.compress(first) + gzip.compress(b"") + gzip.compress(last)
        for encoding in ("gzip", " X-GZIP "):
            with self.subTest(encoding=encoding):
                await self.check(wire, [bytes([byte]) for byte in wire], encoding, plain=first + last,
                                 size=len(first + last))
        empty = gzip.compress(b"")
        await self.check(empty, [empty], "gzip", plain=b"")

    async def test_every_nonempty_member_truncation_fails_even_with_matching_http_length(self):
        good = gzip.compress(b"private-body" * 6)
        for cut in range(len(good)):
            with self.subTest(cut=cut):
                wire = good[:cut]
                await self.check(wire, [wire], "gzip")

    async def test_checksum_size_and_later_member_failures_do_not_publish(self):
        first = gzip.compress(b"first" * 100)
        second = gzip.compress(b"second" * 100)
        bad_crc = second[:-8] + bytes([second[-8] ^ 0xff]) + second[-7:]
        bad_size = second[:-1] + bytes([second[-1] ^ 0xff])
        for tail in (bad_crc, bad_size, second[:-1], b"junk", b"\0"):
            with self.subTest(tail=tail):
                await self.check(first + tail, [first, tail], "gzip")

    async def test_existing_destination_race_does_not_replace_existing_file(self):
        wire = gzip.compress(b"new data")
        with tempfile.TemporaryDirectory() as root, block_external_network():
            dest = Path(root) / "file.bin"

            class PublishDuringRead(httpx.AsyncByteStream):
                async def __aiter__(self):
                    dest.write_bytes(b"existing data")
                    yield wire

            response = httpx.Response(200, stream=PublishDuringRead(), headers={"Content-Encoding": "gzip"})
            async with self.client(response) as http:
                with self.assertRaises(FileExistsError):
                    await bt.Bot("PRIVATE-TEST-TOKEN", http_client=http).download_file("demo", dest)
            self.assertEqual(dest.read_bytes(), b"existing data")
            self.assertEqual(list(Path(root).iterdir()), [dest])

    async def test_large_expansion_stays_bounded_and_honors_cap_before_publishing(self):
        plain = b"z" * 2_100_000
        wire = gzip.compress(plain)
        stream = _RawChunks([wire])
        response = httpx.Response(200, stream=stream, headers={"Content-Encoding": "gzip"})
        with tempfile.TemporaryDirectory() as root, block_external_network():
            dest = Path(root) / "file.bin"
            async with self.client(response) as http:
                with self.assertRaises(bt.FileTooLargeError) as caught:
                    await bt.Bot("PRIVATE-TEST-TOKEN", http_client=http).download_file("demo", dest, max_size=10)
            self.assertLessEqual(caught.exception.received_size, 65_536)
            self.assertEqual(list(Path(root).iterdir()), [])
        self.assertTrue(stream.closed)
        for plain in (plain, b"x" * (65_536 * 4), bytes(range(256)) * 1024):
            wire = gzip.compress(plain)
            stream = _RawChunks([wire])
            response = httpx.Response(200, stream=stream, request=httpx.Request("GET", "https://example.invalid"))
            decoded = [chunk async for chunk in _file_download_chunks(response, "gzip")]
            self.assertEqual(b"".join(decoded), plain)
            self.assertLessEqual(max(map(len, decoded)), 65_536)
            self.assertTrue(stream.closed)

    async def test_preloaded_and_other_codings_keep_existing_httpx_path(self):
        sample = b"original body"
        for coding, encoded, expected in (
            ("gzip", gzip.compress(sample), sample),
            ("deflate", zlib.compress(sample), sample),
            ("gzip, deflate", zlib.compress(gzip.compress(sample)), sample),
            ("identity", sample, sample),
        ):
            for preloaded in (False, True):
                with self.subTest(coding=coding, preloaded=preloaded):
                    if coding == "gzip" and not preloaded:
                        continue
                    headers = {"Content-Encoding": coding, "Content-Length": str(len(encoded))}
                    if preloaded:
                        response = httpx.Response(200, content=encoded, headers=headers)
                    else:
                        response = httpx.Response(200, stream=_RawChunks([encoded]), headers=headers)
                    with tempfile.TemporaryDirectory() as root, block_external_network():
                        dest = Path(root) / "file.bin"
                        with patch("batoon.client.zlib.decompressobj", wraps=zlib.decompressobj) as build:
                            async with self.client(response) as http:
                                await bt.Bot("PRIVATE-TEST-TOKEN", http_client=http).download_file("demo", dest)
                        self.assertEqual(dest.read_bytes(), expected)
                        if preloaded:
                            build.assert_not_called()
