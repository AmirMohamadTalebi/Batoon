"""Read-only Bale new commercial wallet metadata, mocked only."""
import dataclasses
import json
import logging
import traceback
import unittest

import httpx

import batoon as bt
from test_offline_network import block_external_network


TOKEN = "MOCK-PRIVATE-PAYMENT-TOKEN"
BOT = "MOCK-PRIVATE-BOT-TOKEN"
IBAN = "SYNTHETIC-PRIVATE-IBAN"
REPORTED = {"balance": 1234567890, "currency": "IRR", "iban": IBAN, "daily_cashout_enabled": False}


class WalletBalanceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.status = 200
        self.result = REPORTED
        self.failure = None
        self.body = None
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.serve), trust_env=False, follow_redirects=True)
        self.addAsyncCleanup(self.http.aclose)
        self.bale = bt.Bot(BOT, http_client=self.http)
        self.tg = bt.Bot(BOT, platform="telegram", http_client=self.http)

    def serve(self, request):
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.url.host, "tapi.bale.ai")
        self.assertNotIn(TOKEN, str(request.url))
        self.calls.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
        if self.failure:
            raise self.failure(IBAN + TOKEN, request=request)
        if self.body is not None:
            return httpx.Response(200, content=self.body)
        if self.status != 200:
            return httpx.Response(self.status, json={"ok": False, "description": TOKEN + BOT + IBAN,
                                                    "parameters": {"retry_after": 5}},
                                  headers={"Location": "https://redirect.invalid"})
        return httpx.Response(200, content=json.dumps({"ok": True, "result": self.result}, ensure_ascii=True).encode("ascii"))

    def assert_hidden(self, value):
        for text in (TOKEN, BOT, IBAN, "1234567890"):
            self.assertNotIn(text, value)

    async def test_reported_integer_currency_boolean_and_private_snapshot_no_movement(self):
        page = await self.bale.get_wallet_balance(TOKEN)
        self.assertEqual(page, bt.WalletBalance(1234567890, "IRR", False, IBAN))
        self.assert_hidden(repr(page))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            page.balance = 7
        self.assertEqual(self.calls, [("getWalletBalance", {"provider_token": TOKEN})])
        for iban in (None, "", "unverified reported value"):
            self.result = {**REPORTED, "iban": iban, "balance": -1, "daily_cashout_enabled": True}
            self.assertEqual(await self.bale.get_wallet_balance(TOKEN), bt.WalletBalance(-1,"IRR",True,iban))
        self.result = {field:value for field,value in REPORTED.items() if field != "iban"}
        self.assertIsNone((await self.bale.get_wallet_balance(TOKEN)).iban)

    async def test_invalid_token_or_telegram_never_requests(self):
        for token in ("", " ", BOT, True, 1, " " + TOKEN, TOKEN + "\n", "\ud800"):
            with self.assertRaises((ValueError, TypeError)) as error:
                await self.bale.get_wallet_balance(token)
            self.assert_hidden(str(error.exception))
        with self.assertRaisesRegex(ValueError, "only for Bale"):
            await self.tg.get_wallet_balance(TOKEN)
        self.assertEqual(self.calls, [])

    async def test_malformed_response_raises_redacted_semantic_error_no_retry(self):
        cases = [None, [], {}]
        for field, invalid in (("balance", True), ("balance", "1234567890"), ("balance", 1.0),
                               ("currency", "USD"), ("currency", "irr"), ("currency", None),
                               ("daily_cashout_enabled", 0), ("daily_cashout_enabled", None),
                               ("iban", False), ("iban", {IBAN: True}), ("iban", "\ud800")):
            cases.append({**REPORTED, field: invalid})
        for result in cases:
            self.result = result
            before = len(self.calls)
            with self.assertRaises(bt.ResponseError) as error:
                await self.bale.get_wallet_balance(TOKEN)
            self.assert_hidden("".join(traceback.format_exception(error.exception)))
            self.assertIsNone(error.exception.__context__)
            self.assertEqual(len(self.calls), before + 1)

    async def test_unsupported_wallets_provider_failure_never_replay_or_disclose(self):
        for status, failure, body, kind in (
            (403,None,None,bt.APIError), (404,None,None,bt.APIError), (429,None,None,bt.APIError),
            (503,None,None,bt.APIError), (307,None,None,bt.ResponseError),
            (200,httpx.ReadTimeout,None,bt.NetworkError),
            (200,None,b'{"ok":true,"result":{},"result":{}}',bt.ResponseError),
        ):
            self.status, self.failure, self.body = status, failure, body
            before = len(self.calls)
            with self.assertRaises(kind) as error:
                await self.bale.get_wallet_balance(TOKEN)
            self.assert_hidden("".join(traceback.format_exception(error.exception)))
            self.assertIsNone(error.exception.__context__)
            self.assertEqual(len(self.calls), before + 1)
            if isinstance(error.exception, bt.APIError):
                self.assertEqual(error.exception.retry_after, 5)

    async def test_documented_safe_logging_and_raw_error_description_redaction(self):
        loggers = [logging.getLogger("httpx"), logging.getLogger("httpcore")]
        for logger in loggers:
            self.addCleanup(logger.setLevel, logger.level)
        with self.assertLogs(level="DEBUG") as logs:
            for logger in loggers:
                logger.setLevel(logging.WARNING)
            page = await self.bale.get_wallet_balance(TOKEN)
            logging.getLogger("example").info("wallet snapshot received: %r", page)
            self.status = 403
            with self.assertRaises(bt.APIError) as error:
                await self.bale.call("getWalletBalance", provider_token=TOKEN)
            logging.getLogger("example").info("read failed: %s", error.exception)
        self.assert_hidden("\n".join(logs.output))
        self.assertEqual([method for method,_ in self.calls], ["getWalletBalance", "getWalletBalance"])
