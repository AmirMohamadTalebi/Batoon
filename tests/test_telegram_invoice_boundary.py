"""Deferred MockTransport fixtures; no real financial operation is performed."""
import json
import unittest

import httpx

import batoon as bt


def invoice_fields():
    return {
        "title": "Synthetic product", "description": "Synthetic invoice",
        "payload": "private-order", "provider_token": "private-provider",
        "prices": [bt.LabeledPrice("Synthetic price", 42)],
    }


class TelegramInvoiceBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_telegram_typed_invoice_helpers_stop_before_io(self):
        requests = []

        def transport(request):
            requests.append(request)
            return httpx.Response(200, json={"ok": True, "result": True})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("synthetic-token", platform="telegram", http_client=http)
            for method, args in ((bot.send_invoice, (42,)), (bot.create_invoice_link, ())):
                with self.subTest(method=method.__name__), self.assertRaisesRegex(
                    ValueError, "Bale wallet invoices only"
                ) as caught:
                    await method(*args, **invoice_fields())
                self.assertNotIn("private-order", str(caught.exception))
                self.assertNotIn("private-provider", str(caught.exception))
            self.assertEqual(requests, [])

            # Explicit native raw call is untouched. Synthetic mock response
            # carries no usable invoice URL and no payment is made.
            await bot.call("createInvoiceLink", title="Synthetic", description="Synthetic",
                           payload="synthetic", currency="XTR", prices=[{"label": "Synthetic", "amount": 1}])
            self.assertEqual(len(requests), 1)
            self.assertEqual(requests[0].url.host, "api.telegram.org")
            self.assertEqual(json.loads(requests[0].content)["currency"], "XTR")

    async def test_bale_legacy_invoice_shape_unchanged(self):
        calls = []

        def transport(request):
            method = request.url.path.rsplit("/", 1)[-1]
            calls.append((method, json.loads(request.content), request.url.host))
            result = {"message_id": 8, "chat": {"id": 42}} if method == "sendInvoice" else "synthetic-id"
            return httpx.Response(200, json={"ok": True, "result": result})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("synthetic-token", http_client=http)
            self.assertEqual((await bot.send_invoice(42, **invoice_fields())).message_id, 8)
            self.assertEqual(await bot.create_invoice_link(**invoice_fields()), "synthetic-id")
        self.assertEqual([method for method, _, _ in calls], ["sendInvoice", "createInvoiceLink"])
        for _, body, host in calls:
            self.assertEqual(host, "tapi.bale.ai")
            self.assertNotIn("currency", body)
            self.assertEqual(body["provider_token"], "private-provider")
