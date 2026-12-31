"""Synthetic HTTP delay diagnostics, not permission to retry a bot operation."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import batoon as bt

from test_offline_network import block_external_network


class HTTPRetryDiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    async def test_typed_gateway_error_no_json_hints_without_repeating(self):
        for platform in ("bale", "telegram"):
            for status in (429, 503):
                for body in (b"private-marker", b"[]", b'{"ok":false,"description":"private-marker"}'):
                    calls = []

                    def transport(req):
                        calls.append(req.url.path.rsplit("/", 1)[-1])
                        return httpx.Response(status, content=body, headers={"Retry-After": " 00017\t"})

                    with self.subTest(platform=platform, status=status, body=body), block_external_network():
                        async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False) as http:
                            bot = bt.Bot("synthetic-private-token", http_client=http, platform=platform)
                            with self.assertRaises(bt.APIError) as caught:
                                await bot.get_me_user()
                        error = caught.exception
                        self.assertEqual(error.status_code, status)
                        self.assertEqual(error.http_retry_after_seconds, 17)
                        self.assertIsNone(error.retry_after)
                        self.assertEqual(calls, ["getMe"])
                        self.assertIsNone(error.__cause__)
                        self.assertIsNone(error.__context__)
                        for marker in ("private-marker", "synthetic-private-token", "00017"):
                            self.assertNotIn(marker, str(error))
                            self.assertNotIn(marker, repr(error))

    async def test_fields_are_independent_and_only_native_private_http_errors(self):
        for status in (200, 400, 429, 503, 504):
            for platform in ("bale", "telegram"):
                response = httpx.Response(status, headers={"Retry-After": "19"}, json={
                    "ok": False, "error_code": 429, "parameters": {"retry_after": 7},
                })
                async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: response), trust_env=False) as http:
                    bot = bt.Bot("synthetic-token", http_client=http, platform=platform)
                    for method, expected in ((bot.get_me_user, 19 if status in (429, 503) else None),
                                             (bot.get_me, None)):
                        with self.subTest(status=status, platform=platform, method=method.__name__):
                            with self.assertRaises(bt.APIError) as caught:
                                await method()
                            self.assertEqual(caught.exception.retry_after, 7)
                            self.assertEqual(caught.exception.http_retry_after_seconds, expected)
        response = httpx.Response(200, headers={"Retry-After": "19"}, json={
            "ok": True, "result": {"id": 42, "is_bot": True, "first_name": "Synthetic"},
        })
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: response), trust_env=False) as http:
            self.assertEqual((await bt.Bot("synthetic-token", http_client=http).get_me_user()).id, 42)

    async def test_malformed_duplicate_date_zero_or_excessive_header_stays_unknown(self):
        samples = (
            ([], None),
            ([("Retry-After", "1")], 1),
            ([("ReTrY-aFtEr", "0009999999999")], 9_999_999_999),
            ([("Retry-After", "0" * 6000 + "1")], 1),
            ([("Retry-After", "0")], None),
            ([("Retry-After", "+7")], None), ([("Retry-After", "-7")], None),
            ([("Retry-After", "1.0")], None), ([("Retry-After", "1e2")], None),
            ([("Retry-After", "7 8")], None), ([("Retry-After", "7,7")], None),
            ([("Retry-After", "7"), ("Retry-After", "7")], None),
            ([("Retry-After", "7"), ("retry-after", "8")], None),
            ([("Retry-After", "7"), ("retry-after", "")], None),
            ([("Retry-After", "Fri, 31 Dec 1999 23:59:59 GMT")], None),
            ([("Retry-After", "10000000000")], None),
            ([("Retry-After", "9" * 6000)], None),
            ([(b"Retry-After", b"\xb2")], None),
            ([("Retry-After", "\n7\r")], None),
            ([("Retry-After", "\v7\f")], None),
            ([("Retry-After", "private-marker")], None),
        )
        for headers, expected in samples:
            with self.subTest(headers=str(headers)[:80]):
                response = httpx.Response(429, content=b"private-marker", headers=headers)
                async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: response), trust_env=False) as http:
                    with self.assertRaises(bt.APIError) as caught:
                        await bt.Bot("synthetic-token", http_client=http).get_me_user()
                self.assertEqual(caught.exception.http_retry_after_seconds, expected)
                self.assertIsNone(caught.exception.retry_after)
                self.assertNotIn("private-marker", repr(caught.exception))

    async def test_response_hook_before_read_retains_only_header_diagnostic(self):
        seen = []
        consumed = []

        class Body(httpx.AsyncByteStream):
            async def __aiter__(self):
                consumed.append(True)
                yield b'{"ok":false,"description":"private-marker","parameters":{"retry_after":7}}'

        def transport(req):
            seen.append(req.method)
            return httpx.Response(503, stream=Body(), headers={"Retry-After": "14"})

        async def reject(response):
            response.raise_for_status()

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport),
                                     event_hooks={"response": [reject]}, trust_env=False) as http:
            with self.assertRaises(bt.APIError) as caught:
                await bt.Bot("synthetic-token", http_client=http).get_me_user()
        self.assertEqual(seen, ["POST"])
        self.assertEqual(consumed, [])
        self.assertEqual(caught.exception.http_retry_after_seconds, 14)
        self.assertIsNone(caught.exception.retry_after)
        self.assertIsNone(caught.exception.__context__)
        self.assertIsNone(caught.exception.__cause__)
        self.assertNotIn("synthetic-token", repr(caught.exception))

    async def test_custom_response_subclass_has_no_new_header_lookup(self):
        class CustomResponse(httpx.Response):
            def __getattribute__(self, name):
                if name == "headers" and self.__dict__.get("reject_headers", False):
                    raise RuntimeError("unexpected custom header access")
                return super().__getattribute__(name)

        response = CustomResponse(429, json={"ok": False, "parameters": {"retry_after": 7}})
        response.reject_headers = True

        class CustomHTTP:
            async def post(self, *args, **kwargs):
                return response

        with self.assertRaises(bt.APIError) as caught:
            await bt.Bot("synthetic-token", http_client=CustomHTTP()).get_me_user()
        self.assertEqual(caught.exception.retry_after, 7)
        self.assertIsNone(caught.exception.http_retry_after_seconds)

    async def test_exact_response_missing_or_overridden_header_storage_is_unknown(self):
        accesses = []

        class Hook:
            def __get__(self, instance, owner):
                accesses.append("header getter")
                raise RuntimeError("custom header hook")

            def __set__(self, instance, value):
                accesses.append("header setter")
                raise RuntimeError("custom header setter")

        response = httpx.Response(429, headers={"Retry-After": "5"}, json={
            "ok": False, "parameters": {"retry_after": 7},
        })

        class CustomHTTP:
            async def post(self, *args, **kwargs):
                return response

        bot = bt.Bot("synthetic-token", http_client=CustomHTTP())
        with patch.object(httpx.Response, "headers", Hook(), create=True):
            with self.assertRaises(bt.APIError) as caught:
                await bot.get_me_user()
        self.assertEqual(caught.exception.retry_after, 7)
        self.assertIsNone(caught.exception.http_retry_after_seconds)
        self.assertEqual(accesses, [])
        del response.headers
        with self.assertRaises(bt.APIError) as caught:
            await bot.get_me_user()
        self.assertEqual(caught.exception.retry_after, 7)
        self.assertIsNone(caught.exception.http_retry_after_seconds)

    async def test_headers_raw_descriptor_and_malformed_native_storage_are_unknown(self):
        accesses = []

        class MaliciousList(list):
            def __iter__(self):
                accesses.append("list iteration")
                raise RuntimeError("unexpected")

        class MaliciousTuple(tuple):
            def __iter__(self):
                accesses.append("tuple iteration")
                raise RuntimeError("unexpected")

        class MaliciousBytes(bytes):
            def lower(self):
                accesses.append("bytes method")
                raise RuntimeError("unexpected")

        response = httpx.Response(429, headers={"Retry-After": "5"}, json={
            "ok": False, "parameters": {"retry_after": 7},
        })
        headers = response.headers

        class CustomHTTP:
            async def post(self, *args, **kwargs):
                return response

        def fail_raw(_):
            accesses.append("raw getter")
            raise RuntimeError("custom raw descriptor")

        bot = bt.Bot("synthetic-token", http_client=CustomHTTP())

        async def verify():
            with self.assertRaises(bt.APIError) as caught:
                await bot.get_me_user()
            self.assertEqual(caught.exception.retry_after, 7)
            self.assertIsNone(caught.exception.http_retry_after_seconds)

        with patch.object(httpx.Headers, "raw", property(fail_raw)):
            await verify()
        with patch.object(httpx.Headers, "_list", property(fail_raw), create=True):
            await verify()
        native = list(headers._list)
        for bad in (None, {}, MaliciousList(native), [MaliciousTuple(native[0])],
                    [(MaliciousBytes(b"Retry-After"), b"retry-after", b"5")],
                    [(b"Retry-After", b"retry-after", MaliciousBytes(b"5"))],
                    [(b"Retry-After", b"wrong", b"5")],
                    [(b"Retry-After", b"retry-after")], [object()]):
            headers._list = bad
            await verify()
        del headers._list
        await verify()
        headers._list = native
        headers.__dict__["raw"] = object()
        await verify()
        del headers.__dict__["raw"]
        self.assertEqual(accesses, [])
        with self.assertRaises(bt.APIError) as caught:
            await bot.get_me_user()
        self.assertEqual(caught.exception.http_retry_after_seconds, 5)

    async def test_status_descriptor_access_count_matches_baseline_error_path(self):
        # The old response path naturally accesses HTTP status several times.
        # The new diagnostic must not add even one dynamic status lookup.
        response = httpx.Response(429, headers={"Retry-After": "5"}, json={
            "ok": False, "parameters": {"retry_after": 7},
        })
        accesses = []

        class CustomHTTP:
            async def post(self, *args, **kwargs):
                return response

        def status(obj):
            accesses.append(True)
            return obj.__dict__["status_code"]

        bot = bt.Bot("synthetic-token", http_client=CustomHTTP())
        with patch.object(httpx.Response, "status_code", property(status), create=True):
            # Compare to an otherwise identical SDK path without a new hint.
            with patch("batoon.client._reported_http_retry_after_seconds", return_value=None):
                with self.assertRaises(bt.APIError) as original:
                    await bot.get_me_user()
            original_count = len(accesses)
            accesses.clear()
            with self.assertRaises(bt.APIError) as caught:
                await bot.get_me_user()
            self.assertEqual(len(accesses), original_count)
        self.assertEqual(caught.exception.retry_after, original.exception.retry_after)
        self.assertIsNone(caught.exception.http_retry_after_seconds)

    async def test_download_keeps_old_hint_and_cleanup_even_with_hook(self):
        for hook in (False, True):
            for platform in ("bale", "telegram"):
                for status in (429, 503):
                    paths = []

                    def transport(req):
                        paths.append(req.method)
                        if req.method == "POST":
                            return httpx.Response(200, json={"ok": True, "result": {"file_path": "example.bin"}})
                        return httpx.Response(status, headers={"Retry-After": "17"},
                                              content=b"private-marker")

                    async def reject(response):
                        response.raise_for_status()

                    with self.subTest(hook=hook, platform=platform, status=status), tempfile.TemporaryDirectory() as root:
                        target = Path(root) / "download.bin"
                        async with httpx.AsyncClient(transport=httpx.MockTransport(transport),
                                                     event_hooks={"response": [reject] if hook else []},
                                                     trust_env=False) as http:
                            with self.assertRaises(bt.APIError) as caught:
                                await bt.Bot("synthetic-token", platform=platform, http_client=http).download_file("id", target)
                        self.assertEqual(paths, ["POST", "GET"])
                        self.assertEqual(list(Path(root).iterdir()), [])
                        self.assertEqual(caught.exception.retry_after, 17)
                        self.assertEqual(caught.exception.http_retry_after_seconds, 17)
                        self.assertIsNone(caught.exception.__context__)
                        self.assertNotIn("private-marker", repr(caught.exception))

    async def test_polling_does_not_retry_429_using_header_even_when_opted_in(self):
        paths = []

        def transport(req):
            method = req.url.path.rsplit("/", 1)[-1]
            paths.append(method)
            if method == "getUpdates":
                return httpx.Response(429, headers={"Retry-After": "5"}, content=b"private-marker")
            return httpx.Response(200, json={"ok": True, "result": {"url": ""} if method == "getWebhookInfo" else {}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False) as http:
            bot = bt.Bot("synthetic-token", http_client=http)
            with patch("batoon.router.asyncio.sleep", new_callable=AsyncMock) as sleep:
                with self.assertRaises(bt.APIError) as caught:
                    await bt.start_polling(bot, bt.Router(), max_rate_limit_wait=10)
                sleep.assert_not_awaited()
        self.assertEqual(paths, ["getWebhookInfo", "getMe", "getUpdates"])
        self.assertEqual(caught.exception.http_retry_after_seconds, 5)
        self.assertIsNone(caught.exception.retry_after)
        decision = bt.explain_polling_retry(caught.exception, failures=0, max_rate_limit_wait=10)
        self.assertEqual(decision.reason, "rate_limit_hint_missing")
        self.assertFalse(decision.will_retry)
        server = bt.APIError(503, None, "synthetic", http_retry_after_seconds=13)
        self.assertEqual(bt.explain_polling_retry(server, failures=0).delay_seconds, 1)

    def test_constructor_is_backward_compatible_and_bounded(self):
        class IntSubclass(int):
            pass

        old = bt.APIError(429, 429, "synthetic", retry_after=7)
        self.assertIsNone(old.http_retry_after_seconds)
        self.assertEqual(old.args, ("synthetic",))
        for status in (200, 400, 429, 503, 504):
            for value in (1, 9_999_999_999, 10_000_000_000, True, False, 0, -1, 1.5, "7", None, IntSubclass(7)):
                expected = value if type(value) is int and 0 < value <= 9_999_999_999 and status in (429, 503) else None
                with self.subTest(status=status, value=value):
                    error = bt.APIError(status, None, "synthetic", retry_after=9, http_retry_after_seconds=value)
                    self.assertEqual(error.http_retry_after_seconds, expected)
                    self.assertEqual(error.retry_after, 9)
                    self.assertEqual(error.args, ("synthetic",))
