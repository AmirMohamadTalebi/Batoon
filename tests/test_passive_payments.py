"""Synthetic wire payloads; no credentials, money movement or live network."""
import json
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt


def update(payment_key=None, data=None):
    raw = {"update_id": 10}
    if payment_key == "pre_checkout_query":
        raw[payment_key] = data
    else:
        raw["message"] = {"message_id": 2, "chat": {"id": 7}}
        if payment_key:
            raw["message"][payment_key] = data
    return raw


class PassivePaymentTests(unittest.IsolatedAsyncioTestCase):
    async def test_precheckout_is_inspection_only_and_preserves_positional_update(self):
        bot = AsyncMock(spec=bt.Bot)
        raw = update("pre_checkout_query", {"id": "synthetic-order", "from": {"id": 77},
                     "currency": "IRR", "total_amount": 120_003, "invoice_payload": "سفارش-آزمایشی"})
        event = bt.Update.from_dict(bot, raw)
        self.assertEqual((event.pre_checkout_query.id, event.pre_checkout_query.currency,
                          event.pre_checkout_query.total_amount), ("synthetic-order", "IRR", 120_003))
        self.assertIsInstance(event.pre_checkout_query.payer, bt.User)
        self.assertEqual(event.pre_checkout_query.payer.id, 77)
        self.assertEqual(event.pre_checkout_query.invoice_payload, "سفارش-آزمایشی")
        self.assertIs(event.raw, raw)
        self.assertNotIn("synthetic-order", repr(event.pre_checkout_query))
        self.assertNotIn("سفارش", repr(event.pre_checkout_query))
        self.assertIsNone(bt.Update(1, None, {}, None).pre_checkout_query)
        app = bt.App(bot)
        handler = AsyncMock()
        app.on_message(handler)
        app.on_callback(handler)
        await app.dispatch(event)
        handler.assert_not_awaited()
        self.assertFalse(bot.mock_calls)

    def test_invoice_is_not_a_receipt_and_raw_success_fields_are_precise(self):
        bot = AsyncMock(spec=bt.Bot)
        inv = {"title": "Private order", "description": "Private description", "total_amount": 2**40 + 1}
        msg = bt.Update.from_dict(bot, update("invoice", inv)).message
        self.assertIsInstance(msg.invoice, bt.Invoice)
        self.assertEqual(msg.invoice.total_amount, 2**40 + 1)
        self.assertIsNone(msg.successful_payment)
        self.assertNotIn("Private", repr(msg.invoice))
        receipt = {"currency": "IRR", "total_amount": 123, "invoice_payload": "synthetic-payload",
                   "telegram_payment_charge_id": "synthetic-charge", "provider_payment_charge_id": "synthetic-ref"}
        msg = bt.Update.from_dict(bot, update("successful_payment", receipt)).message
        self.assertEqual(msg.successful_payment, bt.SuccessfulPayment(**receipt))
        self.assertNotIn("synthetic", repr(msg.successful_payment))
        self.assertIs(msg.raw["successful_payment"], receipt)
        receipt["currency"] = "UNEXPECTED"
        self.assertEqual(msg.successful_payment.currency, "UNEXPECTED")
        self.assertIsNone(msg.invoice)

    def test_missing_and_bad_raw_shapes_not_reported_as_valid_receipts(self):
        bot = AsyncMock(spec=bt.Bot)
        for name in ("invoice", "successful_payment", "pre_checkout_query"):
            for value in (None, [], {"total_amount": False}, {"total_amount": "100"}):
                event = bt.Update.from_dict(bot, update(name, value))
                item = event.pre_checkout_query if name == "pre_checkout_query" else getattr(event.message, name)
                self.assertIsNone(item)
        wrong_id = {"id": "q", "from": {"id": True}, "currency": "IRR", "total_amount": 1, "invoice_payload": "x"}
        self.assertIsNone(bt.Update.from_dict(bot, update("pre_checkout_query", wrong_id)).pre_checkout_query)
        receipt = {"currency": "IRR", "total_amount": True, "invoice_payload": "x",
                   "telegram_payment_charge_id": "c", "provider_payment_charge_id": "p"}
        self.assertIsNone(bt.Update.from_dict(bot, update("successful_payment", receipt)).message.successful_payment)

    async def test_inquiry_wire_shape_and_all_statuses_including_unknown(self):
        for status in ("pending", "paid", "failed", "rejected", "future-state"):
            reqs = []
            raw = {"id": "synthetic-charge", "status": status, "userID": 77, "amount": 2**40 + 1,
                   "createdAt": 123_456, "unknown": "extra"}
            def transport(req):
                reqs.append((req.url.path.rsplit("/", 1)[-1], json.loads(req.content)))
                return httpx.Response(200, json={"ok": True, "result": raw})
            async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
                tx = await bt.Bot("TEST", http_client=http).inquire_transaction("synthetic-charge")
            self.assertEqual((tx.id, tx.status, tx.user_id, tx.amount, tx.created_at),
                             ("synthetic-charge", status, 77, 2**40 + 1, 123_456))
            self.assertEqual(tx.raw, raw)
            self.assertNotIn("synthetic-charge", repr(tx))
            self.assertEqual(reqs, [("inquireTransaction", {"transaction_id": "synthetic-charge"})])

    async def test_invalid_inquiry_response_and_echoed_server_error_are_sanitized(self):
        valid = {"id": "private-id", "status": "paid", "userID": 77, "amount": 1, "createdAt": 123}
        for body in ([], {**valid, "createdAt": "123"}, {**valid, "amount": False},
                     {**valid, "userID": True}, {**valid, "id": "other-private"},
                     {k: v for k, v in valid.items() if k != "id"}):
            response = httpx.Response(200, json={"ok": True, "result": body})
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: response)) as http:
                with self.assertRaises(bt.ResponseError) as ctx:
                    await bt.Bot("TEST", http_client=http).inquire_transaction("private-id")
                self.assertNotIn("private", str(ctx.exception))
        count = 0
        def transport(req):
            nonlocal count
            count += 1
            return httpx.Response(429, json={"ok": False, "error_code": 429, "description": "private-id secret",
                                            "parameters": {"retry_after": 4}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("TEST", http_client=http)
            for bad, error in (("", ValueError), (" ", ValueError), (2, TypeError)):
                with self.assertRaises(error):
                    await bot.inquire_transaction(bad)
            with self.assertRaises(bt.APIError) as ctx:
                await bot.inquire_transaction("private-id")
        self.assertNotIn("private", str(ctx.exception))
        self.assertEqual((ctx.exception.status_code, ctx.exception.error_code, ctx.exception.retry_after), (429, 429, 4))
        self.assertEqual(count, 1)
