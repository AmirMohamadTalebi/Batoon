"""Offline tests of the complete-file contract; no real token or network."""
from guide_fixture import read_guide

import asyncio
from contextlib import chdir
import gzip
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

import batoon as bt
from test_offline_network import block_external_network


def synthetic_download_environment():
    env = {"BALE_BOT_TOKEN": "SYNTHETIC_ONLY"}
    # Clear real bot credentials without dropping required Windows system context.
    if os.name == "nt" and "SystemRoot" in os.environ:
        env["SystemRoot"] = os.environ["SystemRoot"]
    return env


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

    async def test_download_metadata_rejects_pasted_urls_without_request_or_echo(self):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: self.fail("Unexpected request")),
            trust_env=False,
        ) as http:
            bot = bt.Bot("SYNTHETIC_ONLY", http_client=http)
            with tempfile.TemporaryDirectory() as root:
                target = Path(root) / "download.bin"
                for value in ("https://example.invalid/synthetic-private", "  HTTP://example.invalid/demo"):
                    for operation, args in ((bot.get_file, (value,)), (bot.download_file, (value, target))):
                        with self.assertRaisesRegex(ValueError, "not a download URL") as caught:
                            await operation(*args)
                        self.assertNotIn(value, str(caught.exception))
                        self.assertNotIn("synthetic-private", str(caught.exception))
                self.assertEqual(list(Path(root).iterdir()), [])

    async def test_documented_download_handler_asks_to_resend_and_processes_next_file(self):
        guide = Path(__file__).resolve().parents[1] / "docs" / "media.md"
        section = read_guide(guide).split("## دانلود مستقیم از پیام", 1)[1]
        source = re.search(r"^```python[ \t]*\n(.*?)^```[ \t]*$", section, re.M | re.S)
        self.assertIsNotNone(source, "The direct-download section needs a runnable example.")
        replies = []
        requested_ids = []

        def transport(request):
            if request.method == "GET":
                if request.url.path.endswith("/missing.bin"):
                    return httpx.Response(404)
                self.assertTrue(request.url.path.endswith("/good.bin"))
                return httpx.Response(200, content=b"synthetic")
            data = json.loads(request.content)
            if request.url.path.endswith("/getFile"):
                requested_ids.append(data["file_id"])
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
                     patch.dict(os.environ, synthetic_download_environment(), clear=True):
                    exec(compile(source[1], str(guide), "exec"), namespace)
                router = namespace["router"]
                poll.assert_called_once_with(bot, router)

                for uid, file_id in ((1, "missing"), (2, "attach://invalid"), (3, "good")):
                    await router.dispatch(bot, {"update_id": uid, "message": {
                        "message_id": uid, "chat": {"id": 42, "type": "private"},
                        "document": {"file_id": file_id, "file_unique_id": "synthetic"},
                    }})
                self.assertEqual(requested_ids, ["missing", "good"])
                self.assertEqual(replies, [
                    "فایل در دسترس نیست. لطفاً دوباره بفرستید.",
                    "شناسهٔ فایل قابل استفاده نیست. لطفاً دوباره بفرستید.",
                    "ذخیره شد: 42_3.bin",
                ])
                self.assertEqual(list(Path("downloads").iterdir()), [Path("downloads/42_3.bin")])
                self.assertEqual(Path("downloads/42_3.bin").read_bytes(), b"synthetic")

    async def test_documented_photo_download_ignores_malformed_variants_and_keeps_working(self):
        guide = Path(__file__).resolve().parents[1] / "docs" / "media.md"
        section = read_guide(guide).split("## دانلود مستقیم از پیام", 1)[1]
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
                     patch.dict(os.environ, synthetic_download_environment(), clear=True):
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

    async def test_download_prefers_identity_without_changing_injected_client_defaults(self):
        requests = []

        def transport(request):
            requests.append((request.method, request.headers["accept-encoding"]))
            if request.method == "POST":
                return httpx.Response(200, json={
                    "ok": True, "result": {"file_path": "demo.bin"},
                })
            return httpx.Response(200, content=b"complete")

        with tempfile.TemporaryDirectory() as root:
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(transport), trust_env=False,
                headers={"Accept-Encoding": "gzip"},
            ) as http:
                saved = await bt.Bot("SYNTHETIC", http_client=http).download_file(
                    "demo", Path(root) / "download.bin",
                )
                self.assertEqual(http.headers["accept-encoding"], "gzip")
            self.assertEqual(saved.read_bytes(), b"complete")
        self.assertEqual(requests, [("POST", "gzip"), ("GET", "identity")])

    async def test_download_removes_shared_range_defaults_from_file_get_only(self):
        requests = []

        def transport(request):
            requests.append((request.method, request.headers.get("range"),
                             request.headers.get("if-range"), request.headers["accept-encoding"]))
            if request.method == "POST":
                return httpx.Response(200, json={
                    "ok": True, "result": {"file_path": "demo.bin"},
                })
            if "range" in request.headers:
                return httpx.Response(206, content=b"c", headers={"Content-Range": "bytes 0-0/8"})
            return httpx.Response(200, content=b"complete")

        with tempfile.TemporaryDirectory() as root:
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(transport), trust_env=False,
                headers={"Range": "bytes=0-0", "If-Range": '"snapshot"', "Accept-Encoding": "gzip"},
            ) as http:
                saved = await bt.Bot("SYNTHETIC", http_client=http).download_file(
                    "demo", Path(root) / "download.bin",
                )
                self.assertEqual(http.headers["range"], "bytes=0-0")
                self.assertEqual(http.headers["if-range"], '"snapshot"')
                self.assertEqual(http.headers["accept-encoding"], "gzip")
            self.assertEqual(saved.read_bytes(), b"complete")
        self.assertEqual(requests, [
            ("POST", "bytes=0-0", '"snapshot"', "gzip"),
            ("GET", None, None, "identity"),
        ])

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

    async def test_compressed_stream_checks_encoded_length_without_exposing_header(self):
        compressed = gzip.compress(b"abc")

        class Compressed(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield compressed

        for length in (str(len(compressed) - 1), str(len(compressed) + 1), "private-marker"):
            with self.subTest(length=length), tempfile.TemporaryDirectory() as root:
                target = Path(root) / "result.bin"
                response = httpx.Response(200, stream=Compressed(), headers={
                    "Content-Encoding": "gzip", "Content-Length": length,
                })
                async with self.client(response) as http:
                    with self.assertRaisesRegex(bt.ResponseError, "Content-Length") as caught:
                        await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", target)
                self.assertNotIn("private-marker", str(caught.exception))
                self.assertIsNone(caught.exception.__context__)
                self.assertEqual(list(Path(root).iterdir()), [])

    async def test_preloaded_compressed_response_still_saves_decoded_file(self):
        compressed = gzip.compress(b"abc")
        response = httpx.Response(200, content=compressed, headers={"Content-Encoding": "gzip"})
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "result.bin"
            async with self.client(response) as http:
                saved = await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", target)
            self.assertEqual(saved.read_bytes(), b"abc")

    async def test_cleanup_failure_keeps_original_download_error(self):
        class Chunks(httpx.AsyncByteStream):
            def __init__(self, failure):
                self.failure = failure

            async def __aiter__(self):
                if self.failure is not None:
                    raise self.failure
                yield b"over-limit"

        for failure, expected in (
            (None, bt.FileTooLargeError),
            (asyncio.CancelledError(), asyncio.CancelledError),
            (httpx.ReadError("private-network-details"), bt.NetworkError),
        ):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as root:
                target = Path(root) / "saved.bin"
                response = httpx.Response(200, stream=Chunks(failure))
                async with self.client(response) as http:
                    bot = bt.Bot("SYNTHETIC", http_client=http)
                    with patch.object(Path, "unlink", side_effect=PermissionError("private-path")):
                        with self.assertRaises(expected) as caught:
                            await bot.download_file("demo", target, max_size=1)
                    self.assertIsNone(caught.exception.__context__)
                    self.assertEqual(
                        caught.exception.__notes__, ["Could not remove the temporary download file."]
                    )
                    self.assertNotIn("private-path", str(caught.exception))
                self.assertFalse(target.exists())
                part, = Path(root).iterdir()
                self.assertEqual(part.suffix, ".part")

    async def test_temporary_file_close_failure_preserves_download_error(self):
        class Chunks(httpx.AsyncByteStream):
            def __init__(self, failure):
                self.failure = failure

            async def __aiter__(self):
                yield b"abc"
                if self.failure is not None:
                    raise self.failure

        cases = (
            (None, {}, 1, bt.FileTooLargeError),
            (None, {"Content-Length": "5"}, None, bt.ResponseError),
            (asyncio.CancelledError(), {}, None, asyncio.CancelledError),
            (httpx.ReadError("private-network-details"), {}, None, bt.NetworkError),
            (None, {}, None, OSError),
        )
        for failure, headers, max_size, expected in cases:
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as root:
                target = Path(root) / "saved.bin"
                response = httpx.Response(200, headers=headers, stream=Chunks(failure))
                closed = []

                class CloseFails:
                    def __init__(self, **options):
                        self.stream = tempfile.NamedTemporaryFile(**options)
                        self.name = self.stream.name

                    def write(self, data):
                        return self.stream.write(data)

                    def close(self):
                        self.stream.close()
                        closed.append(True)
                        raise OSError("private-close-details")

                async with self.client(response) as http:
                    with patch("batoon.client.NamedTemporaryFile", side_effect=CloseFails):
                        with self.assertRaises(expected) as caught:
                            await bt.Bot("SYNTHETIC", http_client=http).download_file(
                                "demo", target, max_size=max_size,
                            )
                self.assertEqual(closed, [True])
                self.assertIsNone(caught.exception.__context__)
                if expected is not OSError:
                    self.assertEqual(caught.exception.__notes__, [
                        "Could not close the temporary download file.",
                    ])
                    self.assertNotIn("private-close-details", str(caught.exception))
                self.assertEqual(list(Path(root).iterdir()), [])

    async def test_response_close_failure_keeps_original_download_error(self):
        for defaults in ({}, {"Range": "bytes=0-0"}):
            with self.subTest(defaults=defaults), tempfile.TemporaryDirectory() as root:
                closed = []
                test = self

                class CloseFails(httpx.AsyncByteStream):
                    async def __aiter__(self):
                        test.fail("A partial response must not be read.")
                        yield b""

                    async def aclose(self):
                        closed.append(True)
                        raise httpx.ReadError("private-close-details")

                response = httpx.Response(200, stream=CloseFails(), headers={
                    "Content-Range": "bytes 0-3/8",
                })
                target = Path(root) / "new-directory" / "result.bin"
                async with self.client(response) as http:
                    http.headers.update(defaults)
                    with self.assertRaisesRegex(bt.ResponseError, "Content-Range") as caught:
                        await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", target)
                self.assertEqual(closed, [True])
                self.assertIsNone(caught.exception.__context__)
                self.assertIsNone(caught.exception.__cause__)
                self.assertEqual(caught.exception.__notes__, [
                    "Could not close the file download response.",
                ])
                self.assertFalse(target.parent.exists())

    async def test_translated_download_error_keeps_safe_response_close_note(self):
        for defaults in ({}, {"Range": "bytes=0-0"}):
            with self.subTest(defaults=defaults), tempfile.TemporaryDirectory() as root:
                closed = []

                class ReadAndCloseFail(httpx.AsyncByteStream):
                    async def __aiter__(self):
                        yield b"partial"
                        raise httpx.ReadError("private-read-details")

                    async def aclose(self):
                        closed.append(True)
                        raise httpx.ReadError("private-close-details")

                target = Path(root) / "result.bin"
                response = httpx.Response(200, stream=ReadAndCloseFail())
                async with self.client(response) as http:
                    http.headers.update(defaults)
                    with self.assertRaisesRegex(bt.NetworkError, "Network error while downloading") as caught:
                        await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", target)
                self.assertEqual(closed, [True])
                self.assertIsNone(caught.exception.__context__)
                self.assertIsNone(caught.exception.__cause__)
                self.assertEqual(caught.exception.__notes__, [
                    "Could not close the file download response.",
                ])
                self.assertNotIn("private-", str(caught.exception))
                self.assertEqual(list(Path(root).iterdir()), [])

    async def test_repeated_content_lengths_must_describe_the_same_complete_body(self):
        for headers in ([("Content-Length", "003"), ("Content-Length", "3")],
                        {"Content-Length": "3, 003"}):
            with self.subTest(headers=headers), tempfile.TemporaryDirectory() as root:
                target = Path(root) / "result.bin"
                async with self.client(httpx.Response(200, headers=headers, content=b"abc")) as http:
                    saved = await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", target)
                self.assertEqual(saved.read_bytes(), b"abc")

        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "result.bin"
            response = httpx.Response(200, headers={"Content-Length": "3, 003"}, content=b"ab")
            async with self.client(response) as http:
                with self.assertRaisesRegex(bt.ResponseError, "did not match Content-Length"):
                    await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", target)
            self.assertEqual(list(Path(root).iterdir()), [])

    async def test_transfer_encoding_and_content_length_cannot_frame_the_same_download(self):
        for length in (None, "3"):
            with self.subTest(length=length), tempfile.TemporaryDirectory() as root:
                events = []

                class Chunked(httpx.AsyncByteStream):
                    async def __aiter__(self):
                        events.append("read")
                        yield b"abc"

                    async def aclose(self):
                        events.append("close")

                headers = {"Transfer-Encoding": "chunked"}
                if length is not None:
                    # Even a declaration matching the body is ambiguous here.
                    headers["Content-Length"] = length
                target = Path(root) / "new-directory" / "result.bin"
                response = httpx.Response(200, headers=headers, stream=Chunked())
                async with self.client(response) as http:
                    bot = bt.Bot("SYNTHETIC", http_client=http)
                    if length is None:
                        self.assertEqual(await bot.download_file("demo", target), target)
                        self.assertEqual(target.read_bytes(), b"abc")
                        self.assertEqual(events, ["read", "close"])
                    else:
                        with self.assertRaisesRegex(bt.ResponseError, "both Transfer-Encoding and Content-Length"):
                            await bot.download_file("demo", target)
                        self.assertEqual(events, ["close"])
                        self.assertEqual(list(Path(root).iterdir()), [])

    async def test_invalid_length_stops_before_body_or_directory_creation(self):
        class UnexpectedBody(httpx.AsyncByteStream):
            async def __aiter__(self):
                self.fail_if_consumed()
                yield b""

        for header, reason in (("private-marker", "invalid"), ("2, private-marker", "invalid"),
                               ("3,", "invalid"), ("3, 4", "conflicting")):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as root:
                target = Path(root) / "new-directory" / "result.bin"
                stream = UnexpectedBody()
                stream.fail_if_consumed = lambda: self.fail("malformed length should not read the body")
                response = httpx.Response(200, headers={"Content-Length": header}, stream=stream)
                async with self.client(response) as http:
                    with self.assertRaisesRegex(bt.ResponseError, f"{reason} Content-Length") as caught:
                        await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", target)
                self.assertNotIn("private-marker", str(caught.exception))
                self.assertEqual(list(Path(root).iterdir()), [])

    async def test_body_overrun_stops_stream_before_later_chunks(self):
        requested = []

        class Overrun(httpx.AsyncByteStream):
            async def __aiter__(self):
                requested.append(1)
                yield b"ab"
                requested.append(2)
                yield b"unneeded tail"

        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "result.bin"
            response = httpx.Response(200, headers={"Content-Length": "1"}, stream=Overrun())
            async with self.client(response) as http:
                with self.assertRaisesRegex(bt.ResponseError, "Content-Length"):
                    await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", target)
            self.assertEqual(requested, [1])
            self.assertEqual(list(Path(root).iterdir()), [])

    async def test_injected_status_hook_cannot_leak_raw_download_request_or_publish_file(self):
        token = "synthetic-private-token"
        for status, error_type in (
            (404, bt.FileUnavailableError), (410, bt.FileUnavailableError),
            (307, bt.APIError), (429, bt.APIError), (503, bt.APIError), (206, bt.ResponseError),
        ):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as root:
                calls = []

                class Unread(httpx.AsyncByteStream):
                    async def __aiter__(self):
                        self_test.fail("rejected download must not read the body")
                        yield b""

                self_test = self

                def serve(request):
                    calls.append((request.method, request.url.host))
                    if request.method == "POST":
                        return httpx.Response(200, json={"ok": True, "result": {
                            "file_path": "files/private-download-path.bin",
                        }})
                    return httpx.Response(status, stream=Unread(), headers={
                        "Location": "https://redirect.invalid/"},
                    )

                async def hook(response):
                    response.raise_for_status()

                target = Path(root) / "new-directory" / "result.bin"
                async with httpx.AsyncClient(
                    transport=httpx.MockTransport(serve), event_hooks={"response": [hook]},
                    trust_env=False, follow_redirects=True,
                ) as http:
                    with self.assertRaises(error_type) as caught:
                        await bt.Bot(token, http_client=http).download_file("demo", target)
                error = caught.exception
                self.assertIs(type(error), error_type)
                if isinstance(error, bt.APIError):
                    self.assertEqual(error.status_code, status)
                self.assertNotIn(token, str(error))
                self.assertNotIn("private-download-path", str(error))
                self.assertIsNone(error.__cause__)
                self.assertIsNone(error.__context__)
                self.assertEqual(calls, [("POST", "tapi.bale.ai"), ("GET", "tapi.bale.ai")])
                self.assertFalse(target.parent.exists())

    async def test_download_retry_delay_is_safe_metadata_not_an_automatic_retry(self):
        async def hook(response):
            response.raise_for_status()

        cases = (
            (429, " 0008 ", 8), (503, "12", 12), (404, "12", None),
            (429, "0", None), (429, "8, 9", None), (503, "Wed, 21 Oct 2015 07:28:00 GMT", None),
            (429, "9" * 100, None), (429, "synthetic-private-header", None),
        )
        for use_hook in (False, True):
            for status, value, expected in cases:
                with self.subTest(hook=use_hook, status=status, value=value), tempfile.TemporaryDirectory() as root:
                    calls = []

                    def serve(request):
                        calls.append(request.method)
                        if request.method == "POST":
                            return httpx.Response(200, json={"ok": True, "result": {"file_path": "demo.bin"}})
                        return httpx.Response(status, headers={"Retry-After": value})

                    target = Path(root) / "new-directory" / "result.bin"
                    async with httpx.AsyncClient(
                        transport=httpx.MockTransport(serve),
                        event_hooks={"response": [hook]} if use_hook else None,
                        trust_env=False,
                    ) as http:
                        with self.assertRaises(bt.APIError) as caught:
                            await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", target)
                    error = caught.exception
                    self.assertEqual(error.status_code, status)
                    self.assertEqual(error.retry_after, expected)
                    self.assertIsNone(error.__context__)
                    self.assertIsNone(error.__cause__)
                    self.assertNotIn("synthetic-private-header", str(error))
                    self.assertEqual(calls, ["POST", "GET"])
                    self.assertFalse(target.parent.exists())

    async def test_impossible_destination_parent_fails_without_request(self):
        def unexpected(request):
            self.fail("must not contact the API when the output parent is a file")

        with tempfile.TemporaryDirectory() as root:
            blocked = Path(root) / "ordinary-file"
            blocked.write_bytes(b"original")
            destination = blocked / "download.bin"
            async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected), trust_env=False) as http:
                bot = bt.Bot("SYNTHETIC_ONLY", http_client=http)
                with self.assertRaises(NotADirectoryError):
                    await bot.download_file("demo", destination)
            self.assertEqual(blocked.read_bytes(), b"original")
            self.assertEqual(list(Path(root).iterdir()), [blocked])

    @unittest.skipUnless(os.name == "posix", "uses native POSIX directory symlinks")
    async def test_dangling_parent_fails_locally_but_directory_symlink_still_works(self):
        def unexpected(request):
            self.fail("must not contact the API when the output parent is a dangling symlink")

        with tempfile.TemporaryDirectory() as root:
            directory = Path(root) / "missing-dir"
            link = Path(root) / "parent-link"
            link.symlink_to(directory, target_is_directory=True)
            direct = link / "download.bin"
            nested = link / "new-directory" / "nested" / "download.bin"
            async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected), trust_env=False) as http:
                bot = bt.Bot("SYNTHETIC", http_client=http)
                for destination in (direct, nested):
                    with self.subTest(destination=destination), self.assertRaises(NotADirectoryError) as caught:
                        await bot.download_file("demo", destination)
                    self.assertEqual(caught.exception.filename, link)
            self.assertTrue(link.is_symlink())
            self.assertFalse(directory.exists())

            directory.mkdir()
            self.assertFalse(nested.parent.exists())
            async with self.client(httpx.Response(200, content=b"complete")) as http:
                saved = await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", nested)
            self.assertEqual(saved, nested)
            self.assertEqual((directory / nested.relative_to(link)).read_bytes(), b"complete")

    @unittest.skipUnless(os.name == "posix", "uses native POSIX filename encoding")
    async def test_unencodable_destination_fails_before_network_without_echo(self):
        def no_request(request):
            self.fail("must not contact the API for an unencodable local filename")

        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "synthetic-private-\ud800.bin"
            async with httpx.AsyncClient(transport=httpx.MockTransport(no_request)) as http:
                with self.assertRaisesRegex(ValueError, "local filesystem encoding") as caught:
                    await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", target)
            self.assertNotIn("synthetic-private", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
            self.assertEqual(list(Path(root).iterdir()), [])

    @unittest.skipUnless(os.name == "posix", "uses native POSIX byte filenames")
    async def test_filesystem_encoded_byte_filename_remains_valid(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / os.fsdecode(b"synthetic-\xff.bin")
            async with self.client(httpx.Response(200, content=b"example")) as http:
                saved = await bt.Bot("SYNTHETIC", http_client=http).download_file("demo", target)
            self.assertEqual(saved, target)
            self.assertEqual(os.fsencode(saved.name), b"synthetic-\xff.bin")
            self.assertEqual(saved.read_bytes(), b"example")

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

    async def test_typed_file_path_never_advertises_a_path_download_would_reject(self):
        calls = []
        payload = {"file_id": "demo", "file_unique_id": "synthetic-stable"}

        def serve(request):
            calls.append(request.method)
            self.assertEqual(request.method, "POST")
            return httpx.Response(200, json={"ok": True, "result": payload})

        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "new-directory" / "saved.bin"
            async with httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False) as http:
                bot = bt.Bot("SYNTHETIC", http_client=http)
                for invalid in ("/documents/demo.bin", "documents//demo.bin", "documents\\demo.bin"):
                    with self.subTest(path=invalid):
                        payload["file_path"] = invalid
                        info = await bot.get_file("demo")
                        self.assertIsNone(info.file_path)
                        self.assertEqual(info.raw["file_path"], invalid)
                        with self.assertRaisesRegex(bt.ResponseError, "invalid file path"):
                            await bot.download_file("demo", target)
                payload["file_path"] = "documents/سلام ۱.bin"
                self.assertEqual((await bot.get_file("demo")).file_path, payload["file_path"])
            self.assertFalse(target.parent.exists())
        self.assertEqual(calls, ["POST"] * 7)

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
