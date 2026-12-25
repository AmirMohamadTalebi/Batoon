"""Provider compatibility guards with synthetic transports only."""
import json
import unittest

import httpx

import batoon as bt


class BaleOnlyHelperTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_telegram_rejects_bale_only_methods_before_io(self):
        requests = []

        def transport(request):
            requests.append(request)
            return httpx.Response(200, json={"ok": True, "result": True})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("synthetic-token", platform="telegram", http_client=http)
            with self.assertRaisesRegex(ValueError, "ask_review.*only for Bale"):
                await bot.ask_review(42, 0)
            with self.assertRaisesRegex(ValueError, "inquire_transaction.*only for Bale") as caught:
                await bot.inquire_transaction("private-transaction")
            self.assertNotIn("private-transaction", str(caught.exception))
            self.assertEqual(requests, [])

            # Explicit native raw calls remain caller-owned; the SDK does not
            # reinterpret or fall back from one platform to the other.
            self.assertIs(await bot.call("askReview", user_id=42, delay_seconds=0), True)
            self.assertEqual(len(requests), 1)
            self.assertEqual(requests[0].url.host, "api.telegram.org")

    async def test_default_bale_retains_original_wire_names_and_fields(self):
        calls = []

        def transport(request):
            method = request.url.path.rsplit("/", 1)[-1]
            calls.append((method, json.loads(request.content)))
            result = True if method == "askReview" else {
                "id": "synthetic-charge", "status": "paid", "userID": 42,
                "amount": 1, "createdAt": 123,
            }
            return httpx.Response(200, json={"ok": True, "result": result})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("synthetic-token", http_client=http)
            self.assertIs(await bot.ask_review(42, 0), True)
            self.assertEqual((await bot.inquire_transaction("synthetic-charge")).id, "synthetic-charge")
        self.assertEqual(calls, [
            ("askReview", {"user_id": 42, "delay_seconds": 0}),
            ("inquireTransaction", {"transaction_id": "synthetic-charge"}),
        ])
