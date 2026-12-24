"""Deferred synthetic passive event filters; no payment actions or network."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


INVOICE = {"title": "Synthetic invoice", "description": "Synthetic description", "total_amount": 12}
REPORTED_PAYMENT = {
    "currency": "IRR", "total_amount": 12, "invoice_payload": "SYNTHETIC-ORDER",
    "telegram_payment_charge_id": "SYNTHETIC-CHARGE",
    "provider_payment_charge_id": "SYNTHETIC-PROVIDER",
}
PRECHECKOUT = {"id": "SYNTHETIC-Q", "from": {"id": 82}, "currency": "IRR",
               "total_amount": 12, "invoice_payload": "SYNTHETIC-ORDER"}


def event(**fields):
    return {"update_id": 41, "message": {"message_id": 71, "chat": {"id": 82}, **fields}}


class PassivePaymentFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot, event(**fields)["message"])

    def test_exact_typed_presence_distinguishes_invoice_and_report(self):
        f = bt.filters
        for fields, expected in (
            ({}, (False, False)),
            ({"invoice": INVOICE}, (True, False)),
            ({"successful_payment": REPORTED_PAYMENT}, (False, True)),
            ({"invoice": INVOICE, "successful_payment": REPORTED_PAYMENT}, (True, True)),
            ({"invoice": INVOICE, "successful_payment": {}}, (True, False)),
            ({"invoice": {}, "successful_payment": REPORTED_PAYMENT}, (False, True)),
        ):
            msg = self.message(**fields)
            self.assertEqual((f.invoice.matches(msg), f.successful_payment.matches(msg)), expected)
            for key, value in fields.items():
                self.assertIs(msg.raw[key], value)
        self.assertEqual(self.bot.mock_calls, [])

    def test_malformed_optional_field_is_not_a_typed_result(self):
        for name, valid in (("invoice", INVOICE), ("successful_payment", REPORTED_PAYMENT)):
            rule = getattr(bt.filters, name)
            for raw in (None, [], {}, True, "opaque", {**valid, "total_amount": True},
                        {**valid, "total_amount": "12"}):
                msg = self.message(**{name: raw})
                self.assertFalse(rule.matches(msg))
                self.assertIsNone(getattr(msg, name))
            for key in valid:
                msg = self.message(**{name: {k: v for k, v in valid.items() if k != key}})
                self.assertFalse(rule.matches(msg))
        self.assertEqual(self.bot.mock_calls, [])

    def test_filter_mirrors_current_model_shape_without_transaction_claims(self):
        # Presence is intentionally not an amount/currency policy or remote verification.
        reported = {**REPORTED_PAYMENT, "currency": "UNEXPECTED", "total_amount": -1}
        msg = self.message(successful_payment=reported)
        self.assertIsNotNone(msg.successful_payment)
        self.assertTrue(bt.filters.successful_payment.matches(msg))
        self.assertFalse(bt.filters.invoice.matches(msg))
        self.assertEqual(self.bot.mock_calls, [])

    def test_filter_composition_uses_current_message_fields_only(self):
        f = bt.filters
        rule = f.successful_payment & f.chat_id(82) & ~f.invoice
        self.assertTrue(rule.matches(self.message(successful_payment=REPORTED_PAYMENT)))
        self.assertFalse(rule.matches(self.message(invoice=INVOICE, successful_payment=REPORTED_PAYMENT)))
        forwarded_or_reply = self.message(reply_to_message=event(successful_payment=REPORTED_PAYMENT)["message"])
        self.assertFalse(f.successful_payment.matches(forwarded_or_reply))
        self.assertEqual(self.bot.mock_calls, [])

    async def test_dispatches_each_passive_event_and_separate_precheckout_lane(self):
        report_handler, invoice_handler, fallback, checkout_handler = (AsyncMock() for _ in range(4))
        self.app.on_message(bt.filters.successful_payment)(report_handler)
        self.app.on_message(bt.filters.invoice)(invoice_handler)
        self.app.on_message(fallback)
        self.app.on_pre_checkout_query(checkout_handler)
        await self.app.dispatch(event(invoice=INVOICE))
        invoice_handler.assert_awaited_once()
        report_handler.assert_not_called()
        await self.app.dispatch(event(successful_payment=REPORTED_PAYMENT))
        report_handler.assert_awaited_once()
        await self.app.dispatch(event(successful_payment={}))
        fallback.assert_awaited_once()
        await self.app.dispatch({"update_id": 42, "pre_checkout_query": PRECHECKOUT})
        checkout_handler.assert_awaited_once()
        self.assertEqual(report_handler.await_count, 1)
        self.assertEqual(invoice_handler.await_count, 1)
        self.assertEqual(fallback.await_count, 1)
        self.assertEqual(self.bot.mock_calls, [])


if __name__ == "__main__":
    unittest.main()
