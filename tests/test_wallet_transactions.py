"""Synthetic read-only Bale wallet page tests; no real ledger or credential."""
import json
import traceback
import unittest

import httpx

import batoon as bt
from test_offline_network import block_external_network


_PAYMENT_SECRET = "private-wallet-provider-secret"
_BOT_SECRET = "private-bot-token"
_ITEM = {"amount": 2100, "transaction_type": 178, "date": 1685000000000, "creditDebit": 1, "approval_code": 70123}


class WalletTransactionsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.requests = []
        self.status = 200
        self.failure = None
        self.invalid_json = None
        self.result = {"records": []}
        http = httpx.AsyncClient(transport=httpx.MockTransport(self.serve), trust_env=False, follow_redirects=True)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot(_BOT_SECRET, http_client=http)
        self.telegram = bt.Bot(_BOT_SECRET, http_client=http, platform="telegram")

    def serve(self, request):
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.url.host, "tapi.bale.ai")
        self.assertEqual(request.url.path.rsplit("/", 1)[-1], "getWalletTransactions")
        self.assertNotIn(_PAYMENT_SECRET, str(request.url))
        self.requests.append(json.loads(request.content))
        if self.failure is not None:
            raise self.failure("private request " + _PAYMENT_SECRET, request=request)
        if self.invalid_json is not None:
            return httpx.Response(200, content=self.invalid_json)
        if self.status != 200:
            return httpx.Response(self.status, json={
                "ok": False, "description": _PAYMENT_SECRET + _BOT_SECRET,
                "parameters": {"retry_after": 8},
            }, headers={"Location": "https://redirect.invalid"})
        return httpx.Response(200, json={"ok": True, "result": self.result})

    def assert_private(self, error):
        self.assertIsNone(error.__context__)
        self.assertIsNone(error.__cause__)
        stack = "".join(traceback.format_exception(error))
        self.assertNotIn(_PAYMENT_SECRET, stack)
        self.assertNotIn(_BOT_SECRET, stack)

    async def test_exact_fields_serialization_default_and_short_pages(self):
        no_flag = {**_ITEM, "amount": -12, "transaction_type": 187}
        del no_flag["creditDebit"]
        self.result = {"records": [_ITEM, {**_ITEM, "creditDebit": 0}, no_flag],
                       "provider_token": _PAYMENT_SECRET}
        rows = await self.bot.get_wallet_transactions(
            _PAYMENT_SECRET, page_number=2, page_size=5, from_date=0, to_date=2**45,
        )
        self.assertEqual(self.requests, [{
            "provider_token": _PAYMENT_SECRET, "page_number": 2, "page_size": 5,
            "from_date": 0, "to_date": 2**45,
        }])
        self.assertEqual(rows, [
            bt.WalletTransaction(2100, 178, 1685000000000, 70123, 1),
            bt.WalletTransaction(2100, 178, 1685000000000, 70123, 0),
            bt.WalletTransaction(-12, 187, 1685000000000, 70123, None),
        ])
        for value in (str(70123), "1685000000000", _PAYMENT_SECRET, _BOT_SECRET):
            self.assertNotIn(value, repr(rows))
        self.result = {"records": []}
        self.assertEqual(await self.bot.get_wallet_transactions(_PAYMENT_SECRET), [])
        self.assertEqual(self.requests[-1], {"provider_token": _PAYMENT_SECRET})
        self.assertEqual(len(self.requests), 2)

    async def test_invalid_local_limits_and_other_platform_never_request_anything(self):
        for args in (
            {"page_size": 101}, {"page_number": 0}, {"page_number": 101}, {"page_size": 0},
            {"page_number": True}, {"page_size": 1.0}, {"from_date": 3}, {"to_date": 3},
            {"from_date": False, "to_date": 1}, {"from_date": 2, "to_date": 1},
            {"from_date": -1, "to_date": 2}, {"from_date": 0, "to_date": 2**63},
        ):
            with self.subTest(args=args), self.assertRaises((ValueError, TypeError)) as caught:
                await self.bot.get_wallet_transactions(_PAYMENT_SECRET, **args)
            self.assert_private(caught.exception)
        for token in ("", " ", 1, " " + _PAYMENT_SECRET, _BOT_SECRET, "\ud800"):
            with self.assertRaises((ValueError, TypeError)) as caught:
                await self.bot.get_wallet_transactions(token)
            self.assert_private(caught.exception)
        with self.assertRaisesRegex(ValueError, "only for Bale"):
            await self.telegram.get_wallet_transactions(_PAYMENT_SECRET)
        self.assertEqual(self.requests, [])

    async def test_malformed_or_oversize_page_rejects_whole_page(self):
        cases = [
            ([], None), ({}, None), ({"records": {}}, None),
            ({"records": [_ITEM] * 51}, None), ({"records": [_ITEM, _ITEM]}, 1),
        ]
        for field, bad in (
            ("amount", True), ("transaction_type", "178"), ("date", -1), ("date", None),
            ("approval_code", _PAYMENT_SECRET), ("creditDebit", 2), ("creditDebit", False),
            ("creditDebit", None),
        ):
            cases.append(({"records": [_ITEM, {**_ITEM, field: bad}]}, None))
        for index, (page, size) in enumerate(cases):
            self.result = page
            with self.subTest(index=index), self.assertRaises(bt.ResponseError) as caught:
                await self.bot.get_wallet_transactions(_PAYMENT_SECRET, page_size=size)
            self.assert_private(caught.exception)
        self.assertEqual(len(self.requests), len(cases))

    async def test_errors_and_redirects_never_repeat_or_expose_tokens_or_payload(self):
        for status, failure, body, kind in (
            (307, None, None, bt.ResponseError), (429, None, None, bt.APIError),
            (503, None, None, bt.APIError), (200, httpx.ReadError, None, bt.NetworkError),
            (200, None, b'{"private-wallet-provider-secret"', bt.ResponseError),
            (200, None, b'{"ok":true,"result":{"records":[],"records":[]}}', bt.ResponseError),
        ):
            self.status, self.failure, self.invalid_json = status, failure, body
            before = len(self.requests)
            with self.assertRaises(kind) as caught:
                await self.bot.get_wallet_transactions(_PAYMENT_SECRET)
            self.assertEqual(len(self.requests), before + 1)
            self.assert_private(caught.exception)
            if isinstance(caught.exception, bt.APIError):
                self.assertEqual(caught.exception.retry_after, 8)
