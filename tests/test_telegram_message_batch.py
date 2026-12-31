"""One native Telegram transfer request; no replay or inferred input mapping."""
from collections.abc import Sequence
import json
import unittest

import httpx

import batoon as bt
from test_offline_network import block_external_network


class TelegramMessageBatchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.requests = []
        self.result = []
        self.status = 200
        self.break_transport = False
        self.http = httpx.AsyncClient(
            transport=httpx.MockTransport(self.respond), follow_redirects=True, trust_env=False,
        )
        self.addAsyncCleanup(self.http.aclose)
        self.tg = bt.Bot("TEST-TELEGRAM-TOKEN", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("TEST-BALE-TOKEN", http_client=self.http)

    def respond(self, request):
        self.requests.append((request.url.host, request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
        if self.break_transport:
            raise httpx.ReadError("private-wire-content", request=request)
        if self.status != 200:
            return httpx.Response(self.status, json={
                "ok": False, "description": "private-wire-content", "parameters": {"retry_after": 5},
            }, headers={"location": "https://redirect.invalid/private-wire-content"})
        return httpx.Response(200, json={"ok": True, "result": self.result})

    async def test_exact_batch_request_and_reported_order_without_inference(self):
        self.result = [{"message_id": 86, "unknown": "ignored"}, {"message_id": 0}, {"message_id": 80}]
        result = await self.tg.copy_messages(
            "-0043", "@source", [1, 5, 8, 13], message_thread_id=21,
            disable_notification=False, protect_content=True, remove_caption=False,
        )
        self.assertEqual(result, [86, 0, 80])
        self.assertEqual(self.requests, [("api.telegram.org", "copyMessages", {
            "chat_id": "-0043", "from_chat_id": "@source", "message_ids": [1, 5, 8, 13],
            "message_thread_id": 21, "disable_notification": False, "protect_content": True,
            "remove_caption": False,
        })])
        self.result = []
        self.assertEqual(await self.tg.forward_messages(-43, 21, range(1, 101)), [])
        self.assertEqual(self.requests[-1], ("api.telegram.org", "forwardMessages", {
            "chat_id": -43, "from_chat_id": 21, "message_ids": list(range(1, 101)),
        }))
        self.assertEqual(len(self.requests), 2)

    async def test_invalid_or_bale_input_never_sends_any_batch_or_single_request(self):
        class LongSequence(Sequence):
            def __len__(self):
                raise AssertionError("sequence length must not be trusted")

            def __getitem__(self, index):
                if index > 100:
                    raise AssertionError("snapshot must be bounded")
                return index + 1

        for method in (self.tg.copy_messages, self.tg.forward_messages):
            for ids, expected in (
                ([], ValueError), ([1, 1], ValueError), ([2, 1], ValueError), ([0], ValueError),
                ([-1], ValueError), ([2**63], ValueError), ([True], TypeError), ([1.0], TypeError),
                (["1"], TypeError), ("123", TypeError), (b"1", TypeError), (iter([1]), TypeError),
                (range(1, 102), ValueError), (LongSequence(), ValueError),
            ):
                with self.subTest(ids=ids), self.assertRaises(expected):
                    await method(-43, 21, ids)
            for kwargs in (
                {"disable_notification": 0}, {"protect_content": "true"}, {"message_thread_id": True},
            ):
                with self.assertRaises(TypeError):
                    await method(-43, 21, [1], **kwargs)
            for malformed in (False, 0, "https://example.invalid", 2**52):
                with self.assertRaises((TypeError, ValueError)):
                    await method(malformed, 21, [1])
                with self.assertRaises((TypeError, ValueError)):
                    await method(-43, malformed, [1])
        with self.assertRaises(TypeError):
            await self.tg.copy_messages(-43, 21, [1], remove_caption=1)
        for method in (self.bale.copy_messages, self.bale.forward_messages):
            with self.assertRaisesRegex(ValueError, "only on Telegram"):
                await method(-43, 21, [1])
        self.assertEqual(self.requests, [])

    async def test_invalid_receipts_fail_as_a_whole_and_never_retry_already_possible_sends(self):
        malformed = ({}, [1], [{}], [{"message_id": None}], [{"message_id": False}],
                     [{"message_id": -1}], [{"message_id": 2**63}], [{"message_id": 1}, {"message_id": 2}])
        for method in (self.tg.copy_messages, self.tg.forward_messages):
            for result in malformed:
                self.result = result
                before = len(self.requests)
                with self.subTest(result=result), self.assertRaisesRegex(bt.ResponseError, "valid batch"):
                    await method(-43, 21, [1])
                self.assertEqual(len(self.requests), before + 1)
        self.assertEqual(len(self.requests), 2 * len(malformed))

    async def test_redirect_transport_and_rate_limit_do_not_replay_and_hide_private_details(self):
        for status, transport, kind in (
            (307, False, bt.ResponseError), (429, False, bt.APIError), (503, True, bt.NetworkError),
        ):
            self.status, self.break_transport = status, transport
            before = len(self.requests)
            with self.assertRaises(kind) as caught:
                await self.tg.forward_messages(-43, 21, [1])
            error = caught.exception
            self.assertNotIn("private-wire-content", str(error))
            self.assertNotIn("TEST-TELEGRAM-TOKEN", str(error))
            self.assertIsNone(error.__context__)
            self.assertEqual(len(self.requests), before + 1)
            if isinstance(error, bt.APIError):
                self.assertEqual(error.retry_after, 5)
