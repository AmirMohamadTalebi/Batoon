"""Synthetic native file GET expectations; no live provider requests."""
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

import batoon as bt
import httpx
from batoon import offline_scenario as local
from test_offline_network import block_external_network


def expectation(scenario, file_id, path, content, *, status=200):
    scenario.expect("getFile", {"file_id": file_id}, result={"file_path": path})
    return scenario.expect_file_response(path, content=content, status_code=status)


class OfflineFileResponseTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    async def test_exact_native_file_path_bytes_and_json_sequence_both_platforms(self):
        for platform in ("bale", "telegram"):
            script = bt.OfflineBotScenario(platform=platform)
            path = "media/رسید 1?%#.txt"
            data = b"\0\xff\x01receipt"
            self.assertIs(expectation(script, "demo-id", path, data), script)
            script.expect("getMe", {}, result={"id": 7})
            target = self.root / platform
            async with script.bot() as bot:
                self.assertEqual(script.matched_count, 0)
                self.assertEqual(await bot.download_file("demo-id", target, max_size=len(data)), target)
                self.assertEqual(target.read_bytes(), data)
                self.assertEqual(await bot.get_me(), {"id": 7})
            self.assertEqual((script.matched_count, script.remaining_count), (3, 0))

            empty = bt.OfflineBotScenario(platform=platform)
            expectation(empty, "empty-id", "media/empty", b"")
            async with empty.bot() as bot:
                output = self.root / f"{platform}-empty"
                await bot.download_file("empty-id", output, max_size=0)
                self.assertEqual(output.read_bytes(), b"")
            self.assertEqual(empty.matched_count, 2)

    async def test_partial_batch_and_no_overwrite_preserve_real_native_semantics(self):
        for platform in ("bale", "telegram"):
            script = bt.OfflineBotScenario(platform=platform)
            expectation(script, "first-id", "media/first", b"one")
            expectation(script, "second-id", "media/second", b"too-large")
            folder = self.root / platform
            first, second, third = (folder / str(n) for n in range(3))
            async with script.bot() as bot:
                batch = bt.FileDownloadBatch(bot, [
                    ("first-id", first, 3), ("second-id", second, 2), ("third-id", third, 5),
                ], max_total_size=10)
                self.assertEqual(script.matched_count, 0)
                with self.assertRaises(bt.FileTooLargeError):
                    await batch.save()
                self.assertEqual(batch.progress, bt.FileDownloadProgress("uncertain", 3, 2, 1))
                self.assertEqual(batch.receipts[0].path, first)
                self.assertEqual(first.read_bytes(), b"one")
                self.assertFalse(second.exists())
                self.assertFalse(third.exists())
                self.assertEqual(list(folder.iterdir()), [first])
                with self.assertRaises(RuntimeError):
                    await batch.save()
            self.assertEqual(script.matched_count, 4)

            no_io = bt.OfflineBotScenario(platform=platform)
            async with no_io.bot() as bot:
                with self.assertRaises(FileExistsError):
                    await bot.download_file("existing-id", first)
                self.assertEqual(first.read_bytes(), b"one")
            self.assertEqual(no_io.matched_count, 0)

    async def test_file_status_errors_do_not_publish_or_repeat(self):
        for platform in ("bale", "telegram"):
            for status, error in ((404, bt.FileUnavailableError), (410, bt.FileUnavailableError),
                                  (429, bt.APIError), (503, bt.APIError),
                                  (301, bt.APIError), (206, bt.ResponseError), (204, bt.ResponseError)):
                script = bt.OfflineBotScenario(platform=platform)
                expectation(script, "file-demo", "media/example", b"synthetic", status=status)
                name = self.root / f"{platform}-{status}"
                async with script.bot() as bot:
                    with self.assertRaises(error):
                        await bot.download_file("file-demo", name)
                    self.assertFalse(name.exists())
                self.assertEqual(script.matched_count, 2)

    async def test_wrong_native_reported_path_sticky_and_error_redacted(self):
        for platform in ("bale", "telegram"):
            script = bt.OfflineBotScenario(platform=platform)
            script.expect("getFile", {"file_id": "private-id"}, result={"file_path": "private/wrong"})
            script.expect_file_response("private/expected", content=b"private-bytes")
            with self.assertRaisesRegex(AssertionError, "file request method or destination") as caught:
                async with script.bot() as bot:
                    with self.assertRaises(AssertionError):
                        await bot.download_file("private-id", self.root / platform)
                    with self.assertRaises(AssertionError):
                        await bot.get_me()
            self.assertEqual((script.matched_count, script.remaining_count), (1, 1))
            for marker in ("private-id", "private/wrong", "private/expected", "private-bytes", local._TOKEN):
                self.assertNotIn(marker, str(caught.exception))
                self.assertNotIn(marker, repr(script))
            self.assertFalse((self.root / platform).exists())

    async def test_unconsumed_extra_and_sealed_file_steps(self):
        missing = bt.OfflineBotScenario().expect_file_response("files/one", content=b"x")
        with self.assertRaisesRegex(AssertionError, "unconsumed"):
            async with missing.bot():
                pass
        extra = bt.OfflineBotScenario()
        with self.assertRaisesRegex(AssertionError, "unexpected extra"):
            async with extra.bot() as bot:
                await bot.get_me()
        self.assertEqual(extra.matched_count, 0)

        sealed = bt.OfflineBotScenario()
        async with sealed.bot():
            with self.assertRaisesRegex(RuntimeError, "sealed"):
                sealed.expect_file_response("files/one", content=b"x")
        with self.assertRaisesRegex(RuntimeError, "sealed"):
            sealed.expect_file_response("files/one", content=b"x")
        original = RuntimeError("expected external application failure")
        incomplete = bt.OfflineBotScenario().expect_file_response("files/one", content=b"x")
        with self.assertRaises(RuntimeError) as caught:
            async with incomplete.bot():
                raise original
        self.assertIs(caught.exception, original)

    def test_raw_request_boundary_exact_canonical_encoded_path(self):
        # Explicit expected bytes, independent of the SDK path encoder.
        path = "files/عکس 1?.png"
        escaped = "files/%D8%B9%DA%A9%D8%B3%201%3F.png"
        base = f"https://tapi.bale.ai/file/bot{local._TOKEN}/"
        expected = base + escaped
        identity = {"accept-encoding": "identity"}
        valid = bt.OfflineBotScenario().expect_file_response(path, content=b"demo")
        response = valid._respond(httpx.Request("GET", expected, headers=identity))
        self.assertEqual(response.content, b"demo")
        self.assertEqual(valid.matched_count, 1)
        for method,url,headers,body in (
            ("POST",expected,identity,b""),
            ("GET",expected+"?q=x",identity,b""),
            ("GET",expected.replace("tapi.bale.ai","api.telegram.org"),identity,b""),
            ("GET",base+"files/wrong",identity,b""),
            ("GET",expected,{},b""),
            ("GET",expected,{**identity,"range":"bytes=0-1"},b""),
            ("GET",expected,{**identity,"if-range":"test"},b""),
            ("GET",expected,{**identity,"content-encoding":"gzip"},b""),
            ("GET",expected,identity,b"private-content"),
        ):
            script = bt.OfflineBotScenario().expect_file_response(path, content=b"demo")
            with self.subTest(method=method,url=url,headers=headers):
                with self.assertRaises(AssertionError) as caught:
                    script._respond(httpx.Request(method,url,headers=headers,content=body))
                self.assertNotIn("private-content",str(caught.exception))
                self.assertNotIn(local._TOKEN,str(caught.exception))
                with self.assertRaises(AssertionError):
                    script._respond(httpx.Request("GET",expected,headers=identity))
                self.assertEqual(script.matched_count,0)
        # Streaming request bodies are never accepted or read by the harness.
        streaming = bt.OfflineBotScenario().expect_file_response(path, content=b"demo")
        with self.assertRaisesRegex(AssertionError, "empty file request body") as caught:
            streaming._respond(httpx.Request("GET", expected, headers=identity,
                                             stream=httpx.ByteStream(b"private")))
        self.assertIsNone(caught.exception.__context__)
        with self.assertRaises(AssertionError):
            streaming._respond(httpx.Request("GET", expected, headers=identity))
        self.assertEqual(streaming.matched_count, 0)

    def test_registration_is_bounded_and_rejects_nonplain_fixtures(self):
        class HostileStr(str):
            def __len__(self):
                raise AssertionError("custom string")
        class HostileBytes(bytes):
            def __len__(self):
                raise AssertionError("custom bytes")
        script = bt.OfflineBotScenario()
        for path in ("", "/absolute", "a//b", "../private", "a/./b", "a/..", "https://private.example/x",
                     "a\\b", "private\nmarker", "a\x7fb", "a\x85b", "\ud800", "a" * 1025,
                     "😀" * 1024, HostileStr("a"), Path("a"), 2):
            with self.subTest(path=type(path)):
                with self.assertRaises((TypeError, ValueError)) as caught:
                    script.expect_file_response(path,content=b"ok")
                self.assertNotIn("private",str(caught.exception))
                self.assertEqual(script.remaining_count,0)
        for content in (bytearray(b"x"),memoryview(b"x"),"private-marker",HostileBytes(b"x"),b"x"*(local._MAX_BODY+1)):
            with self.assertRaises((ValueError,TypeError)):
                script.expect_file_response("a",content=content)
        for status in (True,199,600,"200"):
            with self.assertRaises(ValueError):
                script.expect_file_response("a",content=b"",status_code=status)
        self.assertEqual(script.remaining_count,0)

        script.expect_file_response("a",content=b"x"*local._MAX_BODY)
        with patch.object(local,"_MAX_TOTAL",local._MAX_BODY+3):
            script.expect_file_response("b",content=b"x")
            self.assertEqual(script.remaining_count,2)
            with self.assertRaisesRegex(ValueError,"combined fixture"):
                script.expect_file_response("c",content=b"")
            self.assertEqual(script.remaining_count,2)
        with patch.object(local,"_MAX_STEPS",2):
            with self.assertRaisesRegex(ValueError,"too many"):
                script.expect_file_response("d",content=b"")
        self.assertEqual(script.remaining_count,2)

        boundaries = bt.OfflineBotScenario()
        boundaries.expect_file_response("a" * local._MAX_FILE_PATH_CHARS, content=b"")
        # 341 x 4-byte UTF-8 scalar encodes as 4092 ASCII characters, plus four.
        boundaries.expect_file_response("😀" * 341 + "aaaa", content=b"")
        with self.assertRaisesRegex(ValueError, "byte limit"):
            boundaries.expect_file_response("😀" * 341 + "aaaaa", content=b"")
        self.assertEqual(boundaries.remaining_count, 2)


class OfflineFileExampleTests(unittest.TestCase):
    def test_literal_runnable_example(self):
        from test_offline_network import block_external_network
        example=Path(__file__).resolve().parent/"fixtures"/"offline_file_scenario.py"
        with block_external_network():
            runpy.run_path(str(example),run_name="__main__")
