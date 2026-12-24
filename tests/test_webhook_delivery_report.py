import json
import unittest
from dataclasses import FrozenInstanceError

import httpx
import batoon as bt


class WebhookDeliveryReportTests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_statuses_without_endpoint_exposure(self):
        expected = "HTTPS://EXAMPLE.INVALID:88/secret-hook?key=%23value"
        for actual, wanted, status, match in (
            ("", None, "no_webhook_matches", True),
            (expected, expected, "webhook_matches", True),
            (expected, None, "unexpected_webhook", False),
            ("", expected, "webhook_missing", False),
            (expected.lower(), expected, "webhook_mismatch", False),
            ("https://example.invalid:443/secret-hook?key=%23value", expected, "webhook_mismatch", False),
            ("http://example.invalid/secret-hook", expected, "reported_invalid", False),
        ):
            report = bt.WebhookInfo(actual).check_delivery(wanted)
            self.assertEqual(report.status, status)
            self.assertIs(report.matches, match)
            self.assertNotIn("secret-hook", repr(report))

    async def test_single_native_get_no_extra_request(self):
        calls = []
        endpoint = "https://example.invalid:88/وبهوک?key=%23value"

        def respond(request):
            calls.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": {"url": endpoint}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as http:
            bot = bt.Bot("synthetic-webhook-token", http_client=http)
            info = await bot.get_webhook_info()
            self.assertTrue(info.check_delivery(endpoint).matches)
            self.assertEqual(info.check_delivery().status, "unexpected_webhook")
        self.assertEqual(calls, [("getWebhookInfo", {})])

    async def test_url_boundaries_native_validation_neutral(self):
        class CustomText(str):
            pass

        prefix = "https://example.invalid/"
        maximum = prefix + "x" * (4096 - len(prefix))
        self.assertTrue(bt.WebhookInfo(maximum).check_delivery(maximum).matches)
        for value in ("", "http://example.invalid/secret", "https://secret:pw@example.invalid/",
                      "https://example.invalid:80/secret", prefix+"secret#x", prefix+"secret\ud800",
                      prefix+"secret\\x", maximum+"x"):
            with self.assertRaises(ValueError) as caught:
                bt.WebhookInfo("").check_delivery(value)
            self.assertNotIn("secret", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
            if value:
                self.assertEqual(bt.WebhookInfo(value).check_delivery().status, "reported_invalid")
        for value in (True, 7, [], CustomText(prefix)):
            with self.assertRaises(TypeError):
                bt.WebhookInfo("").check_delivery(value)
            self.assertEqual(bt.WebhookInfo(value).check_delivery().status, "reported_invalid")
        self.assertEqual(bt.WebhookInfo(None).check_delivery().status, "reported_invalid")

    async def test_legacy_is_active_and_immutable_report(self):
        info = bt.WebhookInfo("http://example.invalid/secret")
        self.assertTrue(info.is_active)
        report = info.check_delivery()
        self.assertEqual(report.status, "reported_invalid")
        with self.assertRaises(FrozenInstanceError):
            report.status = "webhook_matches"
        with self.assertRaises(TypeError):
            bt.WebhookDeliveryReport()
        with self.assertRaises(TypeError):
            report.__init__()
        with self.assertRaises(TypeError):
            report.__setstate__([])
