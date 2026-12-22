"""Exercise the public webhook API without contacting Bale."""
import json
import unittest

import httpx

import batoon as bt


class WebhookTests(unittest.IsolatedAsyncioTestCase):
    async def test_public_webhook_workflow_and_exact_payloads(self):
        parameters: list[tuple[str, dict]] = []
        configured_url = ""

        async def handle(request: httpx.Request) -> httpx.Response:
            nonlocal configured_url
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.url.host, "tapi.bale.ai")
            method = request.url.path.rsplit("/", 1)[-1]
            params = json.loads(await request.aread())
            parameters.append((method, params))
            if method == "setWebhook":
                configured_url = params["url"]
                result = True
            elif method == "getWebhookInfo":
                result = {"url": configured_url}
            elif method == "deleteWebhook":
                configured_url = ""
                result = True
            else:
                self.fail(f"Unexpected API method: {method}")
            return httpx.Response(200, json={"ok": True, "result": result})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            async with bt.Bot("test-token", http_client=http) as bot:
                self.assertEqual(await bot.get_webhook_info(), bt.WebhookInfo(url=""))
                url = "https://example.com:88/bale"
                self.assertIs(await bot.set_webhook(url), True)
                info = await bot.get_webhook_info()
                self.assertIsInstance(info, bt.WebhookInfo)
                self.assertEqual(info.url, url)
                self.assertIs(info.is_active, True)
                self.assertIs(await bot.delete_webhook(), True)
                self.assertIs((await bot.get_webhook_info()).is_active, False)
                self.assertIs(await bot.set_webhook(""), True)
            self.assertFalse(http.is_closed)
        self.assertEqual(parameters, [
            ("getWebhookInfo", {}),
            ("setWebhook", {"url": "https://example.com:88/bale"}),
            ("getWebhookInfo", {}),
            ("deleteWebhook", {}),
            ("getWebhookInfo", {}),
            ("setWebhook", {"url": ""}),
        ])

    async def test_supported_https_ports_are_preserved(self):
        payloads: list[dict] = []

        def handle(request: httpx.Request) -> httpx.Response:
            payloads.append(json.loads(request.content))
            return httpx.Response(200, json={"ok": True, "result": True})

        urls = ("https://example.com/bale", "https://example.com:443/bale")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            async with bt.Bot("test-token", http_client=http) as bot:
                for url in urls:
                    self.assertIs(await bot.set_webhook(url), True)
        self.assertEqual(payloads, [{"url": url} for url in urls])

    async def test_invalid_url_is_rejected_without_network(self):
        def handle(request: httpx.Request) -> httpx.Response:
            self.fail(f"Unexpected request: {request.method}")

        invalid_urls = (
            "/bale", "http://example.com/bale", "https://", "https://example.com:8443/bale",
            "https://example.com:bad/bale", "https://[broken", " https://example.com/bale",
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            async with bt.Bot("test-token", http_client=http) as bot:
                for url in invalid_urls:
                    with self.subTest(url=url), self.assertRaises(ValueError):
                        await bot.set_webhook(url)
                with self.assertRaises(TypeError):
                    await bot.set_webhook(None)  # type: ignore[arg-type]

    async def test_mutations_preserve_false_and_reject_non_boolean_results(self):
        for result in (False, 1, "true", None):
            def handle(request: httpx.Request) -> httpx.Response:
                return httpx.Response(200, json={"ok": True, "result": result})

            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
                async with bt.Bot("test-token", http_client=http) as bot:
                    for action in (lambda: bot.set_webhook("https://example.com/bale"), bot.delete_webhook):
                        with self.subTest(result=result):
                            if result is False:
                                self.assertIs(await action(), False)
                            else:
                                with self.assertRaises(bt.ResponseError):
                                    await action()

    async def test_get_webhook_info_rejects_malformed_response(self):
        for result in ({}, {"url": None}, {"url": 42}, [], False):
            def handle(request: httpx.Request) -> httpx.Response:
                return httpx.Response(200, json={"ok": True, "result": result})

            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
                async with bt.Bot("test-token", http_client=http) as bot:
                    with self.subTest(result=result), self.assertRaises(bt.ResponseError):
                        await bot.get_webhook_info()

    async def test_api_and_network_errors_are_preserved(self):
        def handle(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/deleteWebhook"):
                raise httpx.ConnectError("offline", request=request)
            return httpx.Response(400, json={
                "ok": False, "error_code": 400, "description": "Invalid endpoint",
            })

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            async with bt.Bot("test-token", http_client=http) as bot:
                with self.assertRaises(bt.APIError):
                    await bot.set_webhook("https://example.com/bale")
                with self.assertRaises(bt.APIError):
                    await bot.get_webhook_info()
                with self.assertRaises(bt.NetworkError):
                    await bot.delete_webhook()

    async def test_webhook_status_hides_url_in_repr_but_preserves_value_and_raw_result(self):
        url = "https://example.invalid/hooks/private-marker?test=query-marker"
        for value in (url, ""):
            def respond(request):
                return httpx.Response(200, json={"ok": True, "result": {"url": value}})
            async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
                bot = bt.Bot("SYNTHETIC", http_client=http)
                info = await bot.get_webhook_info()
                self.assertEqual(info.url, value)
                self.assertEqual(info.is_active, bool(value))
                self.assertEqual(info, bt.WebhookInfo(value))
                for visible in (str(info), repr(info), repr([info])):
                    self.assertNotIn("private-marker", visible)
                    self.assertNotIn("query-marker", visible)
                self.assertEqual(await bot.call("getWebhookInfo"), {"url": value})

    async def test_webhook_api_error_suppresses_description_for_wrappers_and_mixed_case_raw_calls(self):
        marker = "synthetic-private-endpoint"
        endpoint = "https://example.invalid/" + marker
        calls = []
        def respond(request):
            calls.append(request.url.path.rsplit("/", 1)[-1])
            return httpx.Response(429, json={"ok": False, "error_code": 400,
                "description": "could not use " + endpoint, "parameters": {"retry_after": 6}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            bot = bt.Bot("SYNTHETIC", http_client=http)
            for action in (lambda: bot.set_webhook(endpoint), bot.get_webhook_info, bot.delete_webhook,
                           lambda: bot.call("sEtWebHook", url=endpoint),
                           lambda: bot.call("GETwebHOOKinfo"), lambda: bot.call("deleteWEBHOOK")):
                with self.assertRaises(bt.APIError) as caught:
                    await action()
                error = caught.exception
                self.assertEqual((error.status_code, error.error_code, error.retry_after), (429, 400, 6))
                for visible in (error.description, str(error), repr(error)):
                    self.assertNotIn(marker, visible)
                    self.assertNotIn("could not use", visible)
        self.assertEqual(calls, ["setWebhook", "getWebhookInfo", "deleteWebhook",
                                 "sEtWebHook", "GETwebHOOKinfo", "deleteWEBHOOK"])
