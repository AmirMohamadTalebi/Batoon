"""Offline error metadata tests; no requests reach Bale."""
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import batoon as bt


class RetryAfterTests(unittest.IsolatedAsyncioTestCase):
    def test_existing_positional_constructor_and_optional_hint(self):
        old = bt.APIError(400, 101, "no")
        self.assertIsNone(old.retry_after)
        self.assertEqual(old.args, ("no",))
        self.assertEqual((old.status_code, old.error_code, old.description), (400, 101, "no"))
        self.assertEqual(bt.APIError(429, 429, "wait", retry_after=7).retry_after, 7)
        self.assertIsNone(bt.FileUnavailableError(404, None, "gone").retry_after)

    async def test_structured_error_preserves_transport_status_and_never_repeats_send(self):
        for status in (429, 200):
            paths = []
            def transport(request):
                paths.append(request.url.path.rsplit("/", 1)[-1])
                return httpx.Response(status, json={
                    "ok": False, "error_code": 429, "description": "retry TEST_TOKEN",
                    "parameters": {"retry_after": 13, "extra": "not retained"},
                })
            with self.subTest(status=status):
                async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
                    with self.assertRaises(bt.APIError) as raised:
                        await bt.Bot("TEST_TOKEN", http_client=http).send_message(42, "synthetic")
                error = raised.exception
                self.assertEqual((error.status_code, error.error_code, error.retry_after), (status, 429, 13))
                self.assertEqual(error.description, "retry [redacted]")
                self.assertNotIn("TEST_TOKEN", str(error))
                self.assertEqual(paths, ["sendMessage"])

    async def test_ignore_noncanonical_or_malformed_hints(self):
        for params in ({}, {"retry_after": 7}, {"result": {"parameters": {"retry_after": 7}}},
                       {"parameters": []}, {"parameters": None}, {"parameters": {}},
                       *({"parameters": {"retry_after": v}} for v in (True, False, 0, -2, 1.5, "3", None))):
            with self.subTest(params=params):
                response = httpx.Response(429, json={"ok": False, "error_code": 429, **params})
                async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: response)) as http:
                    with self.assertRaises(bt.APIError) as raised:
                        await bt.Bot("TEST_TOKEN", http_client=http).get_me()
                self.assertEqual(raised.exception.status_code, 429)
                self.assertIsNone(raised.exception.retry_after)

    async def test_nondict_error_body_has_no_hint_and_exposes_no_body(self):
        for body in (b"not JSON TEST_TOKEN", b"[]"):
            with self.subTest(body=body):
                response = httpx.Response(429, content=body, headers={"Retry-After": "9"})
                async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: response)) as http:
                    with self.assertRaises(bt.APIError) as raised:
                        await bt.Bot("TEST_TOKEN", http_client=http).get_me()
                self.assertEqual(raised.exception.status_code, 429)
                self.assertIsNone(raised.exception.error_code)
                self.assertIsNone(raised.exception.retry_after)
                self.assertNotIn("TEST_TOKEN", str(raised.exception))

    async def test_custom_status_hook_preserves_api_error_without_leaking_request(self):
        body = b'{"ok":false,"error_code":429,"parameters":{"retry_after":7}}'
        token = "synthetic-private-token"
        for buffered in (False, True):
            calls = []
            consumed = []

            class Body(httpx.AsyncByteStream):
                async def __aiter__(self):
                    consumed.append(True)
                    yield body

            def transport(request):
                calls.append(request.method)
                return httpx.Response(429, stream=Body())

            async def hook(response):
                if buffered:
                    await response.aread()
                response.raise_for_status()

            async with httpx.AsyncClient(
                transport=httpx.MockTransport(transport), event_hooks={"response": [hook]}, trust_env=False,
            ) as http:
                bot = bt.Bot(token, http_client=http)
                for request in (bot.get_me, bot.get_me_user):
                    with self.subTest(buffered=buffered, method=request.__name__):
                        with self.assertRaises(bt.APIError) as caught:
                            await request()
                        error = caught.exception
                        self.assertEqual(error.status_code, 429)
                        self.assertEqual(error.error_code, 429 if buffered else None)
                        self.assertEqual(error.retry_after, 7 if buffered else None)
                        self.assertIsNone(error.__context__)
                        self.assertIsNone(error.__cause__)
                        self.assertNotIn(token, str(error))
            self.assertEqual(calls, ["POST", "POST"])
            self.assertEqual(consumed, [True, True] if buffered else [])

    async def test_polling_returns_429_to_caller_without_sleep_or_retry(self):
        paths = []
        def transport(request):
            method = request.url.path.rsplit("/", 1)[-1]
            paths.append(method)
            if method == "getUpdates":
                return httpx.Response(429, json={"ok": False, "error_code": 429,
                                                  "parameters": {"retry_after": 12}})
            return httpx.Response(200, json={"ok": True, "result": {"url": ""} if method == "getWebhookInfo" else {}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("TEST_TOKEN", http_client=http)
            with patch("batoon.router.asyncio.sleep", new_callable=AsyncMock) as sleep:
                with self.assertRaises(bt.APIError) as raised:
                    await bt.start_polling(bot, bt.Router())
            sleep.assert_not_awaited()
        self.assertEqual(raised.exception.retry_after, 12)
        self.assertEqual(paths, ["getWebhookInfo", "getMe", "getUpdates"])
