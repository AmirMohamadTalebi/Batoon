"""Read-only webhook metadata from a synthetic provider response."""
import asyncio
from dataclasses import FrozenInstanceError, asdict
import json
import unittest

import httpx

import batoon as bt
from test_offline_network import block_external_network


NAMES = ("pending_update_count", "last_error_date", "last_synchronization_error_date")
ENDPOINT = "https://example.invalid/hook/SYNTHETIC_ENDPOINT"
SECRET = "SYNTHETIC_PRIVATE_DETAIL"


class WebhookReportedDiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.result = {"url": ENDPOINT}
        self.payload = None
        self.status = 200
        self.headers = {}
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.serve), trust_env=False,
                                     follow_redirects=True)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("SYNTHETIC_TG_TOKEN", http_client=self.http, platform="telegram")
        self.bale = bt.Bot("SYNTHETIC_BALE_TOKEN", http_client=self.http)

    def serve(self, request):
        method = request.url.path.rsplit("/", 1)[-1]
        self.calls.append((request.method, request.url.host, method, json.loads(request.content)))
        if method == "getMe":
            return httpx.Response(200, json={"ok": True, "result": {"id": 1, "username": "synthetic"}})
        if method == "getUpdates":
            raise asyncio.CancelledError
        if self.payload is not None:
            return httpx.Response(self.status, content=self.payload, headers=self.headers)
        return httpx.Response(self.status, content=json.dumps({"ok": True, "result": self.result}),
                              headers=self.headers)

    def assert_diagnostics(self, info, expected):
        self.assertEqual(tuple(getattr(info, name) for name in NAMES), expected)
        for field, value in zip(NAMES, expected):
            if value is not None:
                self.assertIs(type(getattr(info, field)), int)

    async def test_one_status_request_reports_exact_fields_without_private_response_body(self):
        self.result = {
            "url": ENDPOINT, "pending_update_count": 18, "last_error_date": 1893456000,
            "last_synchronization_error_date": 1893455900,
            "last_error_message": SECRET, "ip_address": "192.0.2.11",
            "secret_token": "SYNTHETIC_WEBHOOK_SECRET", "has_custom_certificate": True,
        }
        info = await self.telegram.get_webhook_info()
        self.assert_diagnostics(info, (18, 1893456000, 1893455900))
        self.assertTrue(info.is_active)
        self.assertTrue(info.check_delivery(ENDPOINT).matches)
        self.assertEqual(self.calls, [("POST", "api.telegram.org", "getWebhookInfo", {})])
        for value in (repr(info), str(info), repr(info.check_delivery(ENDPOINT))):
            for marker in (SECRET, "192.0.2.11", "SYNTHETIC_WEBHOOK_SECRET", "SYNTHETIC_ENDPOINT"):
                self.assertNotIn(marker, value)
        data = asdict(info)
        self.assertEqual(set(data), {"url", "platform", *NAMES})
        self.assertNotIn(SECRET, repr(data))
        for name in ("last_error_message", "ip_address", "secret_token", "raw"):
            self.assertFalse(hasattr(info, name))
        # Explicit raw call remains the caller's opt-in raw provider response.
        self.assertEqual(await self.telegram.call("getWebhookInfo"), self.result)
        self.assertEqual(len(self.calls), 2)

    async def test_unknown_is_distinct_from_zero_and_current_endpoint_configuration(self):
        for url in ("", ENDPOINT):
            self.result = {"url": url}
            info = await self.telegram.get_webhook_info()
            self.assert_diagnostics(info, (None, None, None))
            self.assertEqual(info.is_active, bool(url))
            self.result.update(pending_update_count=0, last_error_date=0, last_synchronization_error_date=0)
            info = await self.telegram.get_webhook_info()
            self.assert_diagnostics(info, (0, 0, 0))
            self.assertEqual(info.is_active, bool(url))
            self.result.update(pending_update_count=2**40, last_error_date=2**32,
                               last_synchronization_error_date=1)
            info = await self.telegram.get_webhook_info()
            self.assert_diagnostics(info, (2**40, 2**32, 1))
            self.assertEqual(info.is_active, bool(url))
        self.assertEqual(len(self.calls), 6)

    async def test_each_malformed_diagnostic_is_unknown_not_other_fields_or_url(self):
        for index, field in enumerate(NAMES):
            for value in (None, True, False, -1, -2**100, 1.0, "5", SECRET, "secret\ud800",
                          [], {}, [5], float("nan"), float("inf")):
                base = dict(zip(NAMES, (5, 6, 7)))
                base[field] = value
                self.result = {"url": ENDPOINT, **base}
                expected = [5, 6, 7]
                expected[index] = None
                with self.subTest(field=field, kind=type(value)):
                    info = await self.telegram.get_webhook_info()
                    self.assert_diagnostics(info, tuple(expected))
                    self.assertTrue(info.is_active)
                    self.assertNotIn(SECRET, repr(info))
        self.assertEqual(len(self.calls), 42)

    async def test_bale_reports_url_only_even_with_extra_telegram_named_fields(self):
        self.result = {"url": ENDPOINT, "pending_update_count": 19, "last_error_date": 10,
                       "last_synchronization_error_date": 22, "last_error_message": SECRET}
        info = await self.bale.get_webhook_info()
        self.assert_diagnostics(info, (None, None, None))
        self.assertEqual(info, bt.WebhookInfo(ENDPOINT))
        self.assertEqual(self.calls, [("POST", "tapi.bale.ai", "getWebhookInfo", {})])
        self.assertEqual(await self.bale.call("getWebhookInfo"), self.result)

    async def test_url_validation_and_ambiguous_response_behavior_unchanged(self):
        for url in (None, 0, False, " ", "http://example.invalid/private",
                    "https://private@example.invalid/hook", "https://example.invalid/hook#private"):
            self.result = {"url": url, "pending_update_count": 5}
            for bot in (self.telegram, self.bale):
                with self.assertRaises(bt.ResponseError) as caught:
                    await bot.get_webhook_info()
                self.assertNotIn("private", str(caught.exception))
        for value in ([], None, {"pending_update_count": 1}):
            self.result = value
            with self.assertRaises(bt.ResponseError):
                await self.telegram.get_webhook_info()
        self.payload = b'{"ok":true,"result":{"url":"","pending_update_count":1,"pending_update_count":2}}'
        with self.assertRaisesRegex(bt.ResponseError, "invalid JSON"):
            await self.telegram.get_webhook_info()

    async def test_custom_adapters_do_not_resolve_extra_descriptors_or_custom_values(self):
        lookups = []
        class CustomResult(dict):
            def get(self, key, *default):
                lookups.append(key)
                if key != "url":
                    raise RuntimeError("extra diagnostic lookup changed adapter behavior")
                return super().get(key, *default)
        class CustomBot(bt.Bot):
            async def _private_request(self, method, params, **options):
                self.called.append((method, params))
                return self.result
        custom = CustomBot("SYNTHETIC", http_client=self.http, platform="telegram")
        custom.called = []
        custom.result = CustomResult(url=ENDPOINT, pending_update_count=5, last_error_date=6)
        info = await custom.get_webhook_info()
        self.assert_diagnostics(info, (None, None, None))
        self.assertEqual(lookups, ["url"])
        self.assertEqual(custom.called, [("getWebhookInfo", {})])

        class StrangeKey:
            def __hash__(self):
                return hash("pending_update_count")
            def __eq__(self, other):
                raise RuntimeError("must not compare arbitrary adapter keys")
        class IntSubclass(int):
            def __ge__(self, other):
                raise RuntimeError("must not compare unsupported integer subclasses")
        custom.result = {"url": ENDPOINT, StrangeKey(): SECRET,
                         "last_error_date": IntSubclass(7), "last_synchronization_error_date": 8}
        info = await custom.get_webhook_info()
        self.assert_diagnostics(info, (None, None, 8))
        self.assertEqual(custom.called, [("getWebhookInfo", {})] * 2)
        self.assertEqual(self.calls, [])

    async def test_poller_still_only_checks_url_and_never_consumes_or_changes_webhook(self):
        self.result = {"url": ENDPOINT, "pending_update_count": 0, "last_error_date": 1}
        with self.assertRaisesRegex(RuntimeError, "Disable the active webhook"):
            await bt.start_polling(self.telegram, bt.Router())
        self.assertEqual([call[2] for call in self.calls], ["getWebhookInfo"])
        self.calls.clear()
        self.result = {"url": "", "pending_update_count": 999, "last_error_date": "bad"}
        with self.assertRaises(asyncio.CancelledError):
            await bt.start_polling(self.telegram, bt.Router())
        self.assertEqual([call[2] for call in self.calls], ["getWebhookInfo", "getMe", "getUpdates"])

    async def test_api_and_redirect_errors_preserve_existing_neutral_diagnostics(self):
        self.status = 429
        self.payload = json.dumps({"ok": False, "error_code": 429, "description": SECRET,
                                   "parameters": {"retry_after": 7, "pending_update_count": 22}})
        with self.assertRaises(bt.APIError) as caught:
            await self.telegram.get_webhook_info()
        self.assertEqual(caught.exception.retry_after, 7)
        self.assertNotIn(SECRET, repr(caught.exception))
        self.assertIsNone(caught.exception.__context__)
        self.status = 307
        self.headers = {"location": "https://redirect.invalid/private"}
        with self.assertRaises(bt.ResponseError) as caught:
            await self.telegram.get_webhook_info()
        self.assertNotIn("private", str(caught.exception))
        self.assertEqual(len(self.calls), 2)

    def test_direct_model_backwards_compatible_identity_frozen_and_keyword_only(self):
        old = bt.WebhookInfo(ENDPOINT, platform="telegram")
        new = bt.WebhookInfo(ENDPOINT, platform="telegram", pending_update_count=4,
                             last_error_date=1, last_synchronization_error_date=2)
        self.assertEqual(old, new)
        self.assertEqual(hash(old), hash(new))
        self.assertEqual(repr(old), repr(new))
        self.assertEqual(bt.WebhookInfo.__match_args__, ("url",))
        self.assertNotEqual(new, bt.WebhookInfo(ENDPOINT))
        self.assert_diagnostics(old, (None, None, None))
        with self.assertRaises(FrozenInstanceError):
            new.pending_update_count = 5
        with self.assertRaises(TypeError):
            bt.WebhookInfo(ENDPOINT, "telegram")
        for field in NAMES:
            with self.assertRaises(ValueError):
                bt.WebhookInfo(ENDPOINT, **{field: 1})
            for value in (True, False, "1", 1.0, [], {}):
                with self.assertRaises(TypeError):
                    bt.WebhookInfo(ENDPOINT, platform="telegram", **{field: value})
            with self.assertRaises(ValueError):
                bt.WebhookInfo(ENDPOINT, platform="telegram", **{field: -1})
