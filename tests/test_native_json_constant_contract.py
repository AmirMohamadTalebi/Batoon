"""Synthetic native typed JSON receipt checks; no provider traffic."""
import asyncio
import json
import math
import unittest
from unittest.mock import patch

import httpx
import batoon as bt

from test_offline_network import block_external_network


_PROFILE = b'{"id":7,"is_bot":true,"first_name":"Synthetic","extra":VALUE}'
_SUCCESS = b'{"ok":true,"result":PROFILE}'
_MESSAGE = "The API success contained a non-JSON numeric literal; the operation outcome is uncertain."
_TOKEN = "synthetic-private-token"


class NativeJSONConstantTests(unittest.IsolatedAsyncioTestCase):
    async def request(self, platform, body, operation="get_me_user", *, status=200, headers=None, hook=None):
        calls = []

        def transport(request):
            calls.append(request.url.path.rsplit("/", 1)[-1])
            return httpx.Response(status, content=body, headers=headers)

        hooks = {"response": [hook]} if hook is not None else None
        with block_external_network():
            async with httpx.AsyncClient(transport=httpx.MockTransport(transport),
                                         event_hooks=hooks, trust_env=False) as http:
                bot = bt.Bot(_TOKEN, platform=platform, http_client=http)
                try:
                    return await getattr(bot, operation)()
                finally:
                    self.assertEqual(len(calls), 1)

    async def test_native_success_rejects_explicit_nonjson_numeric_literals(self):
        for platform in ("bale", "telegram"):
            for token in (b"NaN", b"Infinity", b"-Infinity"):
                for content in (
                    _SUCCESS.replace(b"PROFILE", _PROFILE.replace(b"VALUE", token)),
                    _SUCCESS.replace(b"PROFILE", _PROFILE.replace(b"VALUE", b'{"private-marker":[0,' + token + b']}')),
                    _SUCCESS.replace(b"PROFILE", _PROFILE.replace(b"VALUE", b"null"))[:-1]
                    + b',"private-marker":' + token + b"}",
                ):
                    with self.subTest(platform=platform, token=token, content=content):
                        with self.assertRaises(bt.ResponseError) as caught:
                            await self.request(platform, content)
                        error = caught.exception
                        self.assertEqual(str(error), _MESSAGE)
                        self.assertIsNone(error.__cause__)
                        self.assertIsNone(error.__context__)
                        for secret in (_TOKEN, "private-marker", token.decode()):
                            self.assertNotIn(secret, str(error))
                            self.assertNotIn(secret, repr(error))
                # An explicitly acknowledged side effect must not be reported
                # as confirmed when the full success envelope is malformed.
                with self.assertRaisesRegex(bt.ResponseError, "operation outcome is uncertain"):
                    await self.request(platform, b'{"ok":true,"result":true,"unexpected":' + token + b"}",
                                       "delete_webhook")

    async def test_valid_numbers_quoted_literals_and_existing_exponent_behavior(self):
        value = b'{"s":["NaN","Infinity","-Infinity"],"num":[0,-1,1.5,2e3,-6E-2],"big":1e400,"nothing":null}'
        for platform in ("bale", "telegram"):
            user = await self.request(platform, _SUCCESS.replace(b"PROFILE", _PROFILE.replace(b"VALUE", value)))
            self.assertEqual(user.id, 7)
            extra = user.raw["extra"]
            self.assertEqual(extra["s"], ["NaN", "Infinity", "-Infinity"])
            self.assertEqual(extra["num"], [0, -1, 1.5, 2000, -0.06])
            self.assertTrue(math.isinf(extra["big"]))
            self.assertIsNone(extra["nothing"])
            self.assertTrue(await self.request(platform, b'{"ok":true,"result":true}', "delete_webhook"))

    async def test_raw_and_typed_adapter_error_metadata_remain_compatible(self):
        for platform in ("bale", "telegram"):
            raw = await self.request(platform, _SUCCESS.replace(b"PROFILE", _PROFILE.replace(b"VALUE", b"NaN")),
                                     "get_me")
            self.assertTrue(math.isnan(raw["extra"]))
            calls = []
            def transport(request):
                calls.append(request.url.path.rsplit("/", 1)[-1])
                return httpx.Response(200, content=b'{"ok":true,"result":{"extra":NaN}}')
            with block_external_network():
                async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False) as http:
                    raw = await bt.Bot(_TOKEN, platform=platform, http_client=http).call("syntheticMethod")
            self.assertTrue(math.isnan(raw["extra"]))
            self.assertEqual(calls, ["syntheticMethod"])
            for status in (200, 400, 429, 503):
                for token in (b"NaN", b"Infinity", b"-Infinity"):
                    body = (b'{"ok":false,"error_code":429,"description":"private-marker",'
                            b'"parameters":{"retry_after":7,"migrate_to_chat_id":-99},"extra":' + token + b"}")
                    with self.subTest(platform=platform, status=status, token=token):
                        with self.assertRaises(bt.APIError) as caught:
                            await self.request(platform, body, status=status, headers={"Retry-After": "11"})
                        error = caught.exception
                        self.assertEqual((error.status_code, error.error_code, error.retry_after), (status, 429, 7))
                        self.assertEqual(error.http_retry_after_seconds, 11 if status in (429, 503) else None)
                        self.assertEqual(error.migrate_to_chat_id, -99 if platform == "telegram" else None)
                        self.assertNotIn("private-marker", str(error))
                        self.assertIsNone(error.__cause__)
                        self.assertIsNone(error.__context__)
                # Non-standard values in an error_code or retry field stay
                # unknown exactly as the old parser treated non-int values.
                with self.assertRaises(bt.APIError) as caught:
                    await self.request(platform, b'{"ok":false,"error_code":NaN,"parameters":{"retry_after":Infinity}}',
                                       status=status)
                self.assertIsNone(caught.exception.error_code)
                self.assertIsNone(caught.exception.retry_after)
            # Explicit HTTP failure with a success-like body still belongs to
            # the established APIError classification.
            with self.assertRaises(bt.APIError) as caught:
                await self.request(platform, b'{"ok":true,"result":NaN}', status=503, headers={"Retry-After": "9"})
            self.assertEqual(caught.exception.http_retry_after_seconds, 9)

    async def test_older_parse_and_hook_failure_precedence_preserved(self):
        for platform in ("bale", "telegram"):
            for body in (
                b'{"ok":true,"result":true,"private-marker":NaN,"private-marker":0}',
                b'{"ok":true,"result":true,"private-marker":NaN',
            ):
                with self.assertRaisesRegex(bt.ResponseError, "returned invalid JSON"):
                    await self.request(platform, body, "delete_webhook")
            with self.assertRaisesRegex(bt.ResponseError, "incomplete response"):
                await self.request(platform, b'{"ok":true,"private-marker":NaN}', "delete_webhook")
            with self.assertRaisesRegex(bt.ResponseError, "unexpected response"):
                await self.request(platform, b"NaN", "delete_webhook")
            with self.assertRaisesRegex(bt.ResponseError, "incomplete response"):
                await self.request(platform, b'{"ok":NaN,"result":true}', "delete_webhook")
            # Already strict getUpdates success parsing is untouched.
            with self.assertRaisesRegex(bt.ResponseError, "returned invalid JSON"):
                await self.request(platform, b'{"ok":true,"result":[{"update_id":7,"extra":NaN}]}', "get_updates")

            async def reject(response):
                raise httpx.HTTPStatusError("private-marker", request=response.request, response=response)

            with self.assertRaisesRegex(bt.ResponseError, "HTTP client rejected") as caught:
                await self.request(platform, b'{"ok":true,"result":true,"extra":NaN}', "delete_webhook", hook=reject)
            self.assertIsNone(caught.exception.__cause__)
            self.assertIsNone(caught.exception.__context__)

    async def test_webhook_optional_diagnostics_and_raw_polling_startup_remain_compatible(self):
        body = (b'{"ok":true,"result":{"url":"","pending_update_count":NaN,'
                b'"last_error_date":Infinity,"last_synchronization_error_date":-Infinity}}')
        for platform in ("bale", "telegram"):
            info = await self.request(platform, body, "get_webhook_info")
            self.assertFalse(info.is_active)
            self.assertIsNone(info.pending_update_count)
            self.assertIsNone(info.last_error_date)
            self.assertIsNone(info.last_synchronization_error_date)
            calls = []

            def transport(request):
                method = request.url.path.rsplit("/", 1)[-1]
                calls.append(method)
                if method == "getWebhookInfo":
                    return httpx.Response(200, content=body)
                if method == "getMe":
                    # Polling intentionally reads a legacy/raw startup
                    # profile, not get_me_user's typed model.
                    return httpx.Response(200, content=b'{"ok":true,"result":{"id":7,"username":"synthetic","extra":NaN}}')
                raise asyncio.CancelledError

            with block_external_network():
                async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False) as http:
                    bot = bt.Bot(_TOKEN, platform=platform, http_client=http)
                    with self.assertRaises(asyncio.CancelledError):
                        await bt.start_polling(bot, bt.Router())
            self.assertEqual(calls, ["getWebhookInfo", "getMe", "getUpdates"])

    async def test_custom_response_subclass_and_native_instance_parser_shadows(self):
        raw = _SUCCESS.replace(b"PROFILE", _PROFILE.replace(b"VALUE", b"NaN"))
        calls = []

        class NarrowResponse(httpx.Response):
            def json(self, *, object_pairs_hook):
                calls.append("subclass")
                return super().json(object_pairs_hook=object_pairs_hook)

        # Intentionally custom adapter may return exact stock Response whose
        # json method accepts only the pre-existing kwarg. Preserve that seam.
        class CustomHTTP:
            def __init__(self, response):
                self.response = response

            async def post(self, *args, **kwargs):
                return self.response

        for platform in ("bale", "telegram"):
            response = NarrowResponse(200, content=raw)
            user = await bt.Bot(_TOKEN, platform=platform, http_client=CustomHTTP(response)).get_me_user()
            self.assertTrue(math.isnan(user.raw["extra"]))
            response = httpx.Response(200, content=raw)
            original = response.json

            def narrow(*, object_pairs_hook):
                calls.append("instance")
                return original(object_pairs_hook=object_pairs_hook)

            response.json = narrow
            user = await bt.Bot(_TOKEN, platform=platform, http_client=CustomHTTP(response)).get_me_user()
            self.assertTrue(math.isnan(user.raw["extra"]))
        self.assertEqual(calls, ["subclass", "instance", "subclass", "instance"])

    async def test_custom_class_parser_content_and_json_loader_keep_original_kwarg(self):
        body = _SUCCESS.replace(b"PROFILE", _PROFILE.replace(b"VALUE", b"NaN"))
        response = httpx.Response(200, content=body)
        calls = []
        original = httpx.Response.json
        content = httpx.Response.content
        default_loads = json.loads

        class CustomHTTP:
            async def post(self, *args, **kwargs):
                return response

        def narrow(self, *, object_pairs_hook):
            calls.append("class")
            return original(self, object_pairs_hook=object_pairs_hook)

        def custom_content(self):
            calls.append("content")
            return content.__get__(self, httpx.Response)

        def narrow_loads(data, *, object_pairs_hook):
            calls.append("loader")
            return default_loads(data, object_pairs_hook=object_pairs_hook)

        for patching in (
            patch.object(httpx.Response, "json", narrow),
            patch.object(httpx.Response, "content", property(custom_content)),
            patch.object(json, "loads", narrow_loads),
        ):
            with patching:
                user = await bt.Bot(_TOKEN, http_client=CustomHTTP()).get_me_user()
                self.assertTrue(math.isnan(user.raw["extra"]))
        self.assertEqual(calls, ["class", "content", "loader"])
