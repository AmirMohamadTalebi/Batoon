"""No real API, provider credentials, payable links or customer actions."""
import json
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt


def fields(**overrides):
    return {**dict(title="کتاب", description="Synthetic order", payload="سفارش", provider_token="FAKE_PROVIDER",
                   prices=[bt.LabeledPrice("ردیف", 2**35 + 1), bt.LabeledPrice("ارسال", 117)]), **overrides}


class InvoiceActionTests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_send_link_fields_and_results(self):
        requests = []
        def transport(req):
            name = req.url.path.rsplit("/", 1)[-1]
            requests.append((name, json.loads(req.content)))
            result = {"message_id": 8, "chat": {"id": 42}} if name == "sendInvoice" else "opaque-synthetic"
            return httpx.Response(200, json={"ok": True, "result": result})
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("FAKE_BOT", http_client=http)
            msg = await bot.send_invoice("@demo", **fields(), photo_url="https://example.invalid/p",
                                         reply_to_message_id=7, message_thread_id=9)
            self.assertIsInstance(msg, bt.Message)
            self.assertEqual((msg.message_id, msg.chat.id), (8, 42))
            self.assertEqual(await bot.create_invoice_link(**fields()), "opaque-synthetic")
            await bot.send_invoice(42, **fields())
        body = fields(prices=[{"label": "ردیف", "amount": 2**35 + 1}, {"label": "ارسال", "amount": 117}])
        self.assertEqual(requests, [
            ("sendInvoice", {**body, "chat_id": "@demo", "photo_url": "https://example.invalid/p",
                             "reply_to_message_id": 7, "message_thread_id": 9}),
            ("createInvoiceLink", body), ("sendInvoice", {**body, "chat_id": 42})])

    async def test_character_and_utf8_byte_boundaries_without_network_for_invalid_parameters(self):
        seen = []
        def transport(req):
            seen.append(req.url.path.rsplit("/", 1)[-1])
            return httpx.Response(200, json={"ok": True, "result": "opaque"})
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("FAKE_BOT", http_client=http)
            for size_ok in ("a", "ی" * 64, "😀" * 32):
                await bot.create_invoice_link(**fields(title="ی" * 32, description="ی" * 255, payload=size_ok))
            for bad in ({"title": ""}, {"title": "ی" * 33}, {"description": "x" * 256}, {"description": ""},
                        {"payload": ""}, {"payload": "ی" * 64 + "a"}, {"payload": "😀" * 32 + "a"},
                        {"payload": "\ud800"}, {"provider_token": " "}, {"prices": []}):
                with self.assertRaises(ValueError):
                    await bot.create_invoice_link(**fields(**bad))
            for bad in ({"payload": 7}, {"prices": "row"}, {"prices": [{"label": "x", "amount": 3}]}):
                with self.assertRaises(TypeError):
                    await bot.create_invoice_link(**fields(**bad))
            for bad_kw in ({"message_thread_id": True}, {"reply_to_message_id": 1.5}):
                with self.assertRaises(TypeError):
                    await bot.send_invoice(42, **fields(), **bad_kw)
        self.assertEqual(seen, ["createInvoiceLink"] * 3)
        for bad_amount in (True, False, 150.00, "150"):
            with self.assertRaises(TypeError):
                bt.LabeledPrice("x", bad_amount)
        self.assertNotIn("sensitive-label", repr(bt.LabeledPrice("sensitive-label", 100)))

    async def test_only_explicit_checkout_decision_is_sent(self):
        seen = []
        def transport(req):
            seen.append((req.url.path.rsplit("/", 1)[-1], json.loads(req.content)))
            return httpx.Response(200, json={"ok": True, "result": True})
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("FAKE_BOT", http_client=http)
            with self.assertRaises(TypeError):
                await bot.answer_pre_checkout_query("q")
            for opts, error in (({"ok": 1}, TypeError), ({"ok": False}, ValueError),
                                ({"ok": False, "error_message": " "}, ValueError),
                                ({"ok": True, "error_message": "unexpected"}, ValueError)):
                with self.assertRaises(error):
                    await bot.answer_pre_checkout_query("q", **opts)
            self.assertTrue(await bot.answer_pre_checkout_query("q", ok=False, error_message="سفارش منقضی شده"))
            self.assertTrue(await bot.answer_pre_checkout_query("q", ok=True))
        self.assertEqual(seen, [
            ("answerPreCheckoutQuery", {"pre_checkout_query_id": "q", "ok": False, "error_message": "سفارش منقضی شده"}),
            ("answerPreCheckoutQuery", {"pre_checkout_query_id": "q", "ok": True})])

    async def test_error_redaction_retry_hint_and_never_resubmits(self):
        for response, error in ((httpx.Response(429, json={"ok": False, "error_code": 429,
                                    "description": "FAKE_PROVIDER private-payload fake-query-id",
                                    "parameters": {"retry_after": 3}}), bt.APIError),
                                (httpx.Response(200, json={"ok": True, "result": {"unexpected": "private-payload"}}),
                                 bt.ResponseError)):
            seen = []
            def transport(req):
                seen.append(req.url.path.rsplit("/", 1)[-1])
                return response
            async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
                bot = bt.Bot("FAKE_BOT", http_client=http)
                for operation in (bot.send_invoice(42, **fields()), bot.create_invoice_link(**fields()),
                                  bot.answer_pre_checkout_query("fake-query-id", ok=False, error_message="stop")):
                    with self.assertRaises(error) as exc:
                        await operation
                    for secret in ("FAKE_PROVIDER", "private-payload", "fake-query-id"):
                        self.assertNotIn(secret, str(exc.exception))
                    if error is bt.APIError:
                        self.assertEqual((exc.exception.status_code, exc.exception.retry_after), (429, 3))
            self.assertEqual(seen, ["sendInvoice", "createInvoiceLink", "answerPreCheckoutQuery"])

    async def test_uncertain_network_result_is_not_replayed(self):
        transport = AsyncMock(side_effect=httpx.ReadTimeout("unknown result"))
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("FAKE_BOT", http_client=http)
            for action in (bot.send_invoice(42, **fields()), bot.create_invoice_link(**fields()),
                           bot.answer_pre_checkout_query("q", ok=False, error_message="stop")):
                with self.assertRaises(bt.NetworkError):
                    await action
        self.assertEqual(transport.await_count, 3)
