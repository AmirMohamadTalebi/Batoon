"""Deferred receipt checks: mock sends cannot contact Bale or issue real invoices."""

import json
import unittest

import httpx

import batoon as bt


class NumericMessageDestinationTests(unittest.IsolatedAsyncioTestCase):
    async def test_typed_text_forward_and_invoice_keep_numeric_destination_identity(self):
        requests = []
        response_id = 42

        def respond(request):
            requests.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            return httpx.Response(200, json={
                "ok": True, "result": {"message_id": 1, "chat": {"id": response_id}},
            })

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as http:
            bot = bt.Bot("synthetic-token", http_client=http)

            async def text(target):
                return await bot.send_text(target, "نمونه")

            async def forward(target):
                return await bot.forward_message(target, "@archive", 7)

            async def invoice(target):
                return await bot.send_invoice(
                    target, title="Synthetic", description="Synthetic", payload="fixture",
                    provider_token="synthetic-provider", prices=[bt.LabeledPrice("fixture", 100)],
                )

            for method, send in (("sendMessage", text), ("forwardMessage", forward), ("sendInvoice", invoice)):
                cases = (
                    (42, 42, True), ("42", 42, True), ("00042", 42, True),
                    ("-0042", -42, True), ("-000", 0, True), ("@example", 42, True),
                    ("address", -42, True), ("42", -42, False), ("00042", 711, False),
                    ("-0042", 42, False), ("9" * 5000, 42, False),
                )
                for target, response_id, accepted in cases:
                    with self.subTest(method=method, accepted=accepted, target_length=len(str(target))):
                        before = len(requests)
                        if accepted:
                            self.assertEqual((await send(target)).chat.id, response_id)
                        else:
                            with self.assertRaisesRegex(bt.ResponseError, "requested destination") as caught:
                                await send(target)
                            self.assertNotIn(str(target), str(caught.exception))
                            self.assertNotIn(str(response_id), str(caught.exception))
                        self.assertEqual(len(requests), before + 1)
                        self.assertEqual(requests[-1][0], method)
                        self.assertEqual(requests[-1][1]["chat_id"], target)

            # The raw text API is unchanged, and the original numeric string
            # is never normalized on the wire or silently retried.
            response_id = 711
            self.assertEqual((await bot.send_message("00042", "نمونه"))["chat"]["id"], 711)
            self.assertEqual(requests[-1], ("sendMessage", {"chat_id": "00042", "text": "نمونه"}))
