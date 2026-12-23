"""Synthetic/deferred checks for wallet wrappers; no payable links or live API."""
from collections.abc import Sequence
import json
import unittest

import httpx

import batoon as bt


def invoice_fields(**overrides):
    return {**{
        "title": "نمونه", "description": "Synthetic record", "payload": "synthetic-order",
        "provider_token": "synthetic-wallet-provider", "prices": [bt.LabeledPrice("نمونه", 2**35 + 1)],
    }, **overrides}


class ChangingPrices(Sequence):
    """The typed helper should consume one snapshot, not validate a previous iteration."""
    def __init__(self):
        self.iterations = 0

    def __iter__(self):
        self.iterations += 1
        if self.iterations == 1:
            return iter((bt.LabeledPrice("نمونه", 2**35 + 1),))
        return iter((object(),))

    def __len__(self):
        return 1

    def __getitem__(self, index):
        return (bt.LabeledPrice("نمونه", 2**35 + 1),)[index]


class TypedWalletBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.response = {"ok": True, "result": "synthetic-opaque-invoice-id"}
        self.status = 200
        self.headers = {}

        def respond(request):
            operation = request.url.path.rsplit("/", 1)[-1]
            self.calls.append((operation, json.loads(request.content), request.url.host))
            return httpx.Response(self.status, content=json.dumps(self.response), headers=self.headers)

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), follow_redirects=True,
                                      trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic-wallet-bot-token", http_client=self.http)

    async def test_typed_wallet_requests_never_follow_post_preserving_redirects(self):
        self.headers = {"Location": "https://redirect.invalid/elsewhere"}
        methods = (
            (self.bot.send_invoice, (4,), invoice_fields()),
            (self.bot.create_invoice_link, (), invoice_fields()),
            (self.bot.answer_pre_checkout_query, ("synthetic-private-query",),
             {"ok": False, "error_message": "Synthetic rejection"}),
            (self.bot.inquire_transaction, ("synthetic-private-order",), {}),
        )
        for status in (307, 308):
            self.status = status
            for method, args, kwargs in methods:
                with self.subTest(method=method.__name__, status=status), self.assertRaisesRegex(
                    bt.ResponseError, str(status)
                ) as failed:
                    await method(*args, **kwargs)
                self.assertNotIn("synthetic-private", str(failed.exception))
                self.assertNotIn("synthetic-wallet-provider", str(failed.exception))
        self.assertEqual([operation for operation, _, _ in self.calls],
                         ["sendInvoice", "createInvoiceLink", "answerPreCheckoutQuery", "inquireTransaction"] * 2)
        self.assertTrue(all(host == "tapi.bale.ai" for _, _, host in self.calls))

    async def test_wrong_local_identifier_fails_before_network_without_echo(self):
        for method, args, kwargs, kind in (
            (self.bot.inquire_transaction, ("synthetic-private\ud800",), {}, ValueError),
            (self.bot.answer_pre_checkout_query, ("synthetic-private\ud800",), {"ok": True}, ValueError),
            (self.bot.send_invoice, (False,), invoice_fields(), TypeError),
        ):
            with self.subTest(method=method.__name__), self.assertRaises(kind) as failed:
                await method(*args, **kwargs)
            self.assertNotIn("synthetic-private", str(failed.exception))
        self.assertEqual(self.calls, [])

    async def test_opaque_result_validated_without_assuming_url_or_rewriting_unicode(self):
        self.response["result"] = "شناسهٔ آزمایشی"
        self.assertEqual(await self.bot.create_invoice_link(**invoice_fields()), "شناسهٔ آزمایشی")
        self.response["result"] = "synthetic-private\ud800"
        with self.assertRaises(bt.ResponseError) as failed:
            await self.bot.create_invoice_link(**invoice_fields())
        self.assertIsNone(failed.exception.__context__)
        self.assertNotIn("synthetic-private", str(failed.exception))
        self.assertEqual(len(self.calls), 2)

    async def test_numeric_invoice_confirmation_must_match_requested_chat(self):
        self.response["result"] = {"message_id": 8, "chat": {"id": 17}}
        with self.assertRaisesRegex(bt.ResponseError, "requested destination"):
            await self.bot.send_invoice(4, **invoice_fields())
        self.assertEqual(len(self.calls), 1)
        # A channel name cannot be compared to the numeric response identifier.
        self.assertEqual((await self.bot.send_invoice("@example", **invoice_fields())).chat.id, 17)

    async def test_price_snapshot_is_validated_once_and_not_rounded(self):
        prices = ChangingPrices()
        await self.bot.create_invoice_link(**invoice_fields(prices=prices))
        self.assertEqual(prices.iterations, 1)
        self.assertEqual(self.calls[0][1]["prices"], [{"label": "نمونه", "amount": 2**35 + 1}])
        malformed = bt.LabeledPrice("synthetic-private-label", 1)
        object.__setattr__(malformed, "amount", False)  # Simulate externally corrupted data, not a valid row.
        with self.assertRaisesRegex(TypeError, "amount") as failed:
            await self.bot.create_invoice_link(**invoice_fields(prices=[malformed]))
        self.assertNotIn("synthetic-private-label", str(failed.exception))
        self.assertEqual(len(self.calls), 1)
