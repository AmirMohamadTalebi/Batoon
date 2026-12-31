"""Malformed response encodings are not network outages or safe to publish."""
import gzip
from pathlib import Path
import tempfile
import traceback
import unittest
from unittest.mock import AsyncMock, patch
import zlib

import httpx

import batoon as bt
from test_offline_network import block_external_network


_TOKEN = "SYNTHETIC-PRIVATE-TOKEN"
_BODY = b"private-compressed-response-body"
_PATH = "private-download-name.bin"


class _Chunks(httpx.AsyncByteStream):
    def __init__(self, *chunks):
        self.chunks = chunks
        self.closed = False

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk

    async def aclose(self):
        self.closed = True


class ProviderResponseEncodingTests(unittest.IsolatedAsyncioTestCase):
    def assert_redacted(self, error):
        self.assertIsNone(error.__context__)
        self.assertIsNone(error.__cause__)
        self.assertFalse(hasattr(error, "request"))
        self.assertNotIn(_TOKEN, str(error))
        self.assertNotIn(_PATH, str(error))
        self.assertNotIn(_BODY.decode(), "".join(traceback.format_exception(error)))

    async def test_native_polling_never_retries_corrupt_body(self):
        for platform in ("bale", "telegram"):
            for status in (200, 429, 503):
                seen = []

                def serve(request):
                    method = request.url.path.rsplit("/", 1)[-1]
                    seen.append(method)
                    if method == "getMe":
                        return httpx.Response(200, json={"ok": True, "result": {"id": 1, "username": "testbot"}})
                    if method == "getWebhookInfo":
                        return httpx.Response(200, json={"ok": True, "result": {"url": ""}})
                    self.assertEqual(method, "getUpdates")
                    return httpx.Response(status, stream=_Chunks(_BODY), headers={"Content-Encoding": "gzip"})

                with self.subTest(platform=platform, status=status), block_external_network():
                    async with httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False) as http:
                        bot = bt.Bot(_TOKEN, http_client=http, platform=platform)
                        with patch("batoon.router.asyncio.sleep", new_callable=AsyncMock) as delay:
                            with self.assertRaisesRegex(bt.ResponseError, "getUpdates.*encoding") as caught:
                                await bt.start_polling(bot, bt.Router(), max_rate_limit_wait=20)
                        delay.assert_not_awaited()
                        self.assert_redacted(caught.exception)
                self.assertEqual(seen, ["getWebhookInfo", "getMe", "getUpdates"])

    async def test_true_polling_transport_failures_keep_backoff(self):
        attempted = 0

        def serve(request):
            nonlocal attempted
            method = request.url.path.rsplit("/", 1)[-1]
            if method == "getMe":
                return httpx.Response(200, json={"ok": True, "result": {"id": 1, "username": "testbot"}})
            if method == "getWebhookInfo":
                return httpx.Response(200, json={"ok": True, "result": {"url": ""}})
            self.assertEqual(method, "getUpdates")
            attempted += 1
            error = httpx.ReadTimeout if attempted % 2 else httpx.ReadError
            raise error(_TOKEN, request=request)

        with block_external_network():
            async with httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False) as http:
                bot = bt.Bot(_TOKEN, http_client=http)
                with patch("batoon.router.asyncio.sleep", new_callable=AsyncMock) as delay:
                    with self.assertRaises(bt.NetworkError) as caught:
                        await bt.start_polling(bot, bt.Router())
                self.assertEqual([c.args for c in delay.await_args_list], [(1,), (2,), (4,)])
                self.assert_redacted(caught.exception)
        self.assertEqual(attempted, 4)

    async def test_late_corrupt_deflate_closes_download_and_removes_partial_file(self):
        # A large initial chunk emits bytes; an invalid checksum then fails.
        data = zlib.compress(bytes(range(256)) * 500)
        chunks = _Chunks(data[:-4], bytes(byte ^ 0xff for byte in data[-4:]))
        seen = []

        def serve(request):
            seen.append(request.method)
            if request.method == "POST":
                return httpx.Response(200, json={"ok": True, "result": {"file_path": _PATH}})
            return httpx.Response(200, stream=chunks, headers={"Content-Encoding": "deflate"})

        with tempfile.TemporaryDirectory() as root, block_external_network():
            dest = Path(root) / "out.bin"
            async with httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False) as http:
                with self.assertRaisesRegex(bt.ResponseError, "download.*encoding") as caught:
                    await bt.Bot(_TOKEN, http_client=http).download_file("test", dest)
                self.assert_redacted(caught.exception)
            self.assertEqual(list(Path(root).iterdir()), [])
        self.assertEqual(seen, ["POST", "GET"])
        self.assertTrue(chunks.closed)

    async def test_unread_corrupt_download_preserves_status_hook_rate_limit(self):
        chunks = _Chunks(_BODY)

        def serve(request):
            if request.method == "POST":
                return httpx.Response(200, json={"ok": True, "result": {"file_path": _PATH}})
            return httpx.Response(429, stream=chunks, headers={"Content-Encoding": "gzip", "Retry-After": "7"})

        async def status(response):
            response.raise_for_status()

        with tempfile.TemporaryDirectory() as root, block_external_network():
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(serve), trust_env=False, event_hooks={"response": [status]},
            ) as http:
                with self.assertRaises(bt.APIError) as caught:
                    await bt.Bot(_TOKEN, http_client=http).download_file("test", Path(root) / "out.bin")
            self.assertEqual(caught.exception.status_code, 429)
            self.assertEqual(caught.exception.retry_after, 7)
            self.assert_redacted(caught.exception)
            self.assertEqual(list(Path(root).iterdir()), [])

    async def test_valid_api_encoding_is_still_decoded(self):
        data = gzip.compress(b'{"ok":true,"result":true}')

        def serve(request):
            return httpx.Response(200, stream=_Chunks(data), headers={"Content-Encoding": "gzip"})

        with block_external_network():
            async with httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False) as http:
                self.assertIs(await bt.Bot(_TOKEN, http_client=http).call("getUpdates"), True)
