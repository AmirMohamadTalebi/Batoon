"""Synthetic/deferred tests for the typed webhook and manual update boundary."""
import json
import unittest

import httpx

import batoon as bt


class TypedWebhookBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.payload = {"ok": True, "result": True}
        self.status = 200
        self.headers = {}

        def respond(request):
            operation = request.url.path.rsplit("/", 1)[-1]
            self.calls.append((operation, json.loads(request.content), request.url.host,
                               request.extensions["timeout"]["read"]))
            # ASCII serialization can represent a malformed lone surrogate in a server fixture.
            return httpx.Response(self.status, content=json.dumps(self.payload), headers=self.headers)

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), follow_redirects=True,
                                      trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic-webhook-token", http_client=self.http)

    async def test_invalid_urls_fail_before_request_without_echo_or_exception_context(self):
        urls = (
            "https://synthetic-private:pw@example.invalid/hook",
            "https://@example.invalid/hook",
            "https://example.invalid/synthetic-private#fragment",
            "https://example.invalid/synthetic-private#",
            "https://example.invalid/synthetic-private\\end",
            "https://example.invalid:/synthetic-private",
            "https://[::1]suffix/synthetic-private",
            "https://example.invalid/\x00synthetic-private",
            "https://example.invalid/\x7fsynthetic-private",
            "https://example.invalid/synthetic-private\ud800",
            "https://example.invalid:\ud800/synthetic-private",
        )
        for url in urls:
            with self.subTest(case=urls.index(url)), self.assertRaisesRegex(ValueError, "Webhook URL") as raised:
                await self.bot.set_webhook(url)
            self.assertNotIn("synthetic-private", str(raised.exception))
            self.assertIsNone(raised.exception.__context__)
        self.assertEqual(self.calls, [])

    async def test_valid_urls_are_preserved_exactly_and_blank_string_explicitly_disables(self):
        endpoints = ("HTTPS://EXAMPLE.INVALID:88/مسیر?opaque=%23value", "https://[2001:db8::1]:443/hooks", "")
        for endpoint in endpoints:
            self.assertIs(await self.bot.set_webhook(endpoint), True)
        self.assertEqual([params for _, params, _, _ in self.calls], [{"url": endpoint} for endpoint in endpoints])

    async def test_malformed_nonempty_status_is_not_treated_as_inactive_for_polling(self):
        self.payload["result"] = {"url": "https://synthetic-private@example.invalid/hook"}
        with self.assertRaises(bt.ResponseError) as malformed:
            await self.bot.get_webhook_info()
        self.assertNotIn("synthetic-private", str(malformed.exception))
        self.assertIsNone(malformed.exception.__context__)
        with self.assertRaises(bt.ResponseError):
            await bt.App(self.bot).start()
        self.assertEqual([name for name, *_ in self.calls], ["getWebhookInfo", "getWebhookInfo"])
        self.payload["result"] = {"url": ""}
        self.assertFalse((await self.bot.get_webhook_info()).is_active)

    async def test_redirected_typed_calls_do_not_replay_post_or_acknowledge_again(self):
        self.status = 307
        self.headers = {"Location": "https://redirect.invalid/elsewhere"}
        for method, args, kwargs in (
            (self.bot.set_webhook, ("https://example.invalid/private-hook",), {}),
            (self.bot.get_webhook_info, (), {}),
            (self.bot.delete_webhook, (), {}),
            (self.bot.get_updates, (), {"offset": -1, "timeout": 45}),
        ):
            with self.subTest(method=method.__name__), self.assertRaisesRegex(bt.ResponseError, "307"):
                await method(*args, **kwargs)
        self.assertEqual([name for name, *_ in self.calls], [
            "setWebhook", "getWebhookInfo", "deleteWebhook", "getUpdates",
        ])
        self.assertTrue(all(host == "tapi.bale.ai" for _, _, host, _ in self.calls))
        self.assertEqual(self.calls[-1][1:], ({"offset": -1, "timeout": 45}, "tapi.bale.ai", 50))

    async def test_single_manual_update_failure_keeps_diagnostics_without_private_echoes(self):
        self.status = 429
        self.payload = {"ok": False, "error_code": 429, "description": "synthetic-private hook URL",
                        "parameters": {"retry_after": 7}}
        with self.assertRaises(bt.APIError) as failed:
            await self.bot.get_updates(offset=0, limit=1, timeout=0)
        self.assertEqual((failed.exception.status_code, failed.exception.error_code,
                          failed.exception.retry_after), (429, 429, 7))
        self.assertNotIn("synthetic-private", failed.exception.description)
        self.assertEqual(self.calls, [("getUpdates", {"offset": 0, "limit": 1, "timeout": 0}, "tapi.bale.ai", 10)])
