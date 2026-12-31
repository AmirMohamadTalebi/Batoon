"""Injected HTTPX hook rejection is not a confirmation; offline synthetic transport only."""
import json
import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt
import httpx

from test_offline_network import block_external_network


class ExplicitHTTPHookRejectionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())

    @staticmethod
    async def reject(response):
        await response.aread()
        # A caller can reject an otherwise successful buffered response. This
        # is deliberate application policy, not stock raise_for_status().
        raise httpx.HTTPStatusError("private-hook-marker", request=response.request, response=response)

    async def test_buffered_success_rejected_on_typed_and_raw_paths_no_replay(self):
        for platform in ("bale", "telegram"):
            for status in (200, 201, 299):
                for typed in (False, True):
                    seen = []
                    reads = []

                    class Body(httpx.AsyncByteStream):
                        async def __aiter__(self):
                            reads.append(True)
                            yield b'{"ok":true,"result":{"id":42,"is_bot":true,"first_name":"private-result-marker"}}'

                    def transport(request):
                        seen.append(request.url.path.rsplit("/", 1)[1])
                        return httpx.Response(status, stream=Body())

                    with self.subTest(platform=platform, status=status, typed=typed):
                        async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False,
                                                     event_hooks={"response": [self.reject]}) as http:
                            bot = bt.Bot("synthetic-private-token", http_client=http, platform=platform)
                            with self.assertRaisesRegex(bt.ResponseError, "operation outcome is uncertain") as caught:
                                await (bot.get_me_user if typed else bot.get_me)()
                        self.assertEqual(seen, ["getMe"])
                        self.assertEqual(reads, [True])
                        error = caught.exception
                        self.assertIsNone(error.__cause__)
                        self.assertIsNone(error.__context__)
                        self.assertFalse(hasattr(error, "request"))
                        self.assertFalse(hasattr(error, "response"))
                        for marker in ("synthetic-private-token", "private-hook-marker", "private-result-marker"):
                            self.assertNotIn(marker, repr(error))
                            self.assertNotIn(marker, str(error))

    async def test_rejected_successful_send_returns_no_confirmed_message_and_never_replays(self):
        for platform in ("bale", "telegram"):
            seen = []

            def transport(request):
                seen.append((request.url.path.rsplit("/", 1)[1], json.loads(request.content)))
                return httpx.Response(200, json={"ok": True, "result": {
                    "message_id": 9, "chat": {"id": 42, "type": "private"}, "text": "synthetic-private-text",
                }})

            with self.subTest(platform=platform):
                async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False,
                                             event_hooks={"response": [self.reject]}) as http:
                    bot = bt.Bot("synthetic-private-token", platform=platform, http_client=http)
                    with self.assertRaises(bt.ResponseError) as caught:
                        await bot.send_text(42, "synthetic-private-text")
                self.assertEqual(seen, [("sendMessage", {"chat_id": 42, "text": "synthetic-private-text"})])
                self.assertNotIn("synthetic-private-text", str(caught.exception))
                self.assertNotIn("synthetic-private-token", repr(caught.exception))
                self.assertNotIn("private-hook-marker", str(caught.exception))

    async def test_provider_errors_retain_existing_structured_metadata(self):
        for platform in ("bale", "telegram"):
            for status in (200, 429, 503):
                for typed in (False, True):
                    seen = []

                    def transport(request):
                        seen.append(request.url.path.rsplit("/", 1)[1])
                        return httpx.Response(status, headers={"Retry-After": "9"}, json={
                            "ok": False, "error_code": 429,
                            "description": "retry synthetic-private-token",
                            "parameters": {"retry_after": 7, "migrate_to_chat_id": -1000000000042},
                        })

                    with self.subTest(platform=platform, status=status, typed=typed):
                        async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False,
                                                     event_hooks={"response": [self.reject]}) as http:
                            bot = bt.Bot("synthetic-private-token", platform=platform, http_client=http)
                            with self.assertRaises(bt.APIError) as caught:
                                await (bot.get_me_user if typed else bot.get_me)()
                        error = caught.exception
                        self.assertEqual(seen, ["getMe"])
                        self.assertEqual(error.status_code, status)
                        self.assertEqual(error.error_code, 429)
                        self.assertEqual(error.retry_after, 7)
                        self.assertEqual(error.http_retry_after_seconds, 9 if typed and status != 200 else None)
                        self.assertEqual(error.migrate_to_chat_id, -1000000000042 if typed and platform == "telegram" else None)
                        self.assertEqual(error.description, "getMe failed." if typed else "retry [redacted]")
                        self.assertIsNone(error.__context__)
                        self.assertNotIn("private-hook-marker", repr(error))

    async def test_unread_rejection_does_not_read_body_or_change_existing_status_error(self):
        for status in (200, 429, 503, 307, 304):
            reads = []
            calls = []

            class Body(httpx.AsyncByteStream):
                async def __aiter__(self):
                    reads.append(True)
                    yield b'{"ok":true,"result":{"id":42,"is_bot":true,"first_name":"private-result-marker"}}'

            def transport(request):
                calls.append(request.method)
                return httpx.Response(status, stream=Body(), headers={
                    "Retry-After": "9", "Location": "https://example.invalid/private",
                })

            async def reject_without_read(response):
                raise httpx.HTTPStatusError("private-hook-marker", request=response.request, response=response)

            with self.subTest(status=status):
                async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False,
                                             follow_redirects=True, event_hooks={"response": [reject_without_read]}) as http:
                    bot = bt.Bot("synthetic-private-token", http_client=http)
                    if status in (429, 503):
                        with self.assertRaises(bt.APIError) as caught:
                            await bot.get_me_user()
                        self.assertEqual(caught.exception.status_code, status)
                        self.assertIsNone(caught.exception.retry_after)
                        self.assertEqual(caught.exception.http_retry_after_seconds, 9)
                    else:
                        expected = ("getMe returned invalid JSON (HTTP 200)." if status == 200
                                    else f"getMe returned an unexpected HTTP status ({status}).")
                        with self.assertRaises(bt.ResponseError) as caught:
                            await bot.get_me_user()
                        self.assertEqual(str(caught.exception), expected)
                    self.assertTrue(http.follow_redirects)
                self.assertEqual(calls, ["POST"])
                self.assertEqual(reads, [])
                self.assertIsNone(caught.exception.__context__)
                self.assertNotIn("private-hook-marker", str(caught.exception))
                self.assertNotIn("synthetic-private-token", str(caught.exception))

    async def test_malformed_buffered_rejection_keeps_original_error_and_file_unavailable(self):
        for body, message in (
            (b"not-json", "getMe returned invalid JSON (HTTP 200)."),
            (b"[]", "getMe returned an unexpected response."),
            (b'{"ok":true}', "getMe returned an incomplete response."),
            (b'{"ok":1,"result":{}}', "getMe returned an incomplete response."),
        ):
            calls = []

            def transport(req):
                calls.append(req.method)
                return httpx.Response(200, content=body)

            with self.subTest(body=body):
                async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False,
                                             event_hooks={"response": [self.reject]}) as http:
                    with self.assertRaises(bt.ResponseError) as caught:
                        await bt.Bot("synthetic-private-token", http_client=http).get_me_user()
                self.assertEqual(str(caught.exception), message)
                self.assertEqual(calls, ["POST"])

        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200, json={
            "ok": False, "description": "file not found",
        })), trust_env=False, event_hooks={"response": [self.reject]}) as http:
            with self.assertRaises(bt.FileUnavailableError):
                await bt.Bot("synthetic-private-token", http_client=http).get_file("synthetic-file-id")

    async def test_no_rejection_preserves_normal_success_and_hook_reads_once(self):
        reads = []

        class Body(httpx.AsyncByteStream):
            async def __aiter__(self):
                reads.append(True)
                yield b'{"ok":true,"result":{"id":42,"is_bot":true,"first_name":"Synthetic"}}'

        async def observe(response):
            await response.aread()

        for hooks in ([], [observe]):
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200, stream=Body())),
                                         trust_env=False, event_hooks={"response": hooks}) as http:
                bot = bt.Bot("synthetic-private-token", http_client=http)
                self.assertEqual((await bot.get_me_user()).id, 42)
        self.assertEqual(reads, [True, True])

    async def test_polling_hook_rejects_update_batch_before_bind_dispatch_cursor_or_retry(self):
        for platform in ("bale", "telegram"):
            seen = []

            def transport(request):
                method = request.url.path.rsplit("/", 1)[1]
                seen.append((method, json.loads(request.content)))
                result = (
                    {"url": ""} if method == "getWebhookInfo" else
                    {"id": 1, "is_bot": True, "username": "testbot"} if method == "getMe" else
                    [{"update_id": 17, "message": {"message_id": 17, "chat": {"id": 21}, "text": "synthetic"}}]
                )
                return httpx.Response(200, json={"ok": True, "result": result})

            async def hook(response):
                if response.request.url.path.endswith("/getUpdates"):
                    await self.reject(response)

            with self.subTest(platform=platform):
                async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False,
                                             event_hooks={"response": [hook]}) as http:
                    app = bt.App(bt.Bot("synthetic-private-token", platform=platform, http_client=http))
                    handler, on_error, store = AsyncMock(), AsyncMock(), AsyncMock(spec=bt.OffsetStore)
                    store.load.return_value = 17
                    app.on_message(handler)
                    with (
                        patch("batoon.client.Update.from_dict", side_effect=AssertionError("unexpected binding")),
                        patch("batoon.router.asyncio.sleep", new_callable=AsyncMock) as sleep,
                        self.assertRaisesRegex(bt.ResponseError, "operation outcome is uncertain"),
                    ):
                        await app.start(offset_store=store, on_error=on_error)
                    for blocked in (handler, on_error, sleep, store.save):
                        blocked.assert_not_awaited()
                    store.load.assert_awaited_once()
            self.assertEqual(seen, [
                ("getWebhookInfo", {}), ("getMe", {}), ("getUpdates", {"offset": 17, "timeout": 20}),
            ])

    async def test_custom_adapter_result_indexing_keeps_old_single_access_on_rejection(self):
        trace = []

        class TrackingEnvelope(dict):
            def __getitem__(self, key):
                trace.append(("getitem", key))
                if self.raise_on_result and key == "result":
                    raise RuntimeError("adapter result lookup failed")
                return super().__getitem__(key)

        envelope = TrackingEnvelope(ok=True, result={"id": 42})
        envelope.raise_on_result = False

        class CustomResponse(httpx.Response):
            def json(self, **kwargs):
                trace.append(("json", None))
                return envelope

        response = CustomResponse(200, request=httpx.Request("POST", "https://example.invalid/private"))

        class CustomHTTP:
            async def post(self, *args, **kwargs):
                trace.append(("post", None))
                raise httpx.HTTPStatusError("private-hook-marker", request=response.request, response=response)

        bot = bt.Bot("synthetic-private-token", http_client=CustomHTTP())
        with self.assertRaises(bt.ResponseError) as caught:
            await bot.get_me()
        self.assertEqual(trace, [("post", None), ("json", None), ("getitem", "result")])
        self.assertNotIn("private-hook-marker", repr(caught.exception))
        trace.clear()
        envelope.raise_on_result = True
        # Preserve an injected adapter's established result lookup exception;
        # only a path that would return success is prevented from doing so.
        with self.assertRaisesRegex(RuntimeError, "adapter result lookup failed"):
            await bot.get_me()
        self.assertEqual(trace, [("post", None), ("json", None), ("getitem", "result")])
