"""Explicit single Telegram moderation request; all IDs/messages are synthetic."""
import asyncio
from collections.abc import Sequence
import json
import unittest

import httpx

import batoon as bt
from test_offline_network import block_external_network


class TelegramDeleteMessagesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.reply = lambda _: httpx.Response(200, json={"ok": True, "result": True})
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.serve), trust_env=False,
                                     follow_redirects=True)
        self.addAsyncCleanup(self.http.aclose)
        self.tg = bt.Bot("SYNTHETIC_TG", http_client=self.http, platform="telegram")
        self.bale = bt.Bot("SYNTHETIC_BALE", http_client=self.http)

    def serve(self, request):
        self.calls.append((request.method, request.url.host, request.url.path.rsplit("/", 1)[-1],
                           json.loads(request.content)))
        return self.reply(request)

    async def test_exact_order_duplicates_and_bounds_in_one_request(self):
        for chat, ids in (
            (-43, [8, 3, 8]), ("-00043", (2**63 - 1, 1)), ("@synthetic_chat", range(100, 0, -1)),
            (2**52 - 1, [1]), (-(2**52 - 1), [2]), ("42", [2, 2]),
        ):
            with self.subTest(chat=chat, ids=ids):
                before = len(self.calls)
                self.assertIs(await self.tg.delete_messages(chat, ids), True)
                self.assertEqual(self.calls[before:], [("POST", "api.telegram.org", "deleteMessages",
                                                        {"chat_id": chat, "message_ids": list(ids)})])
        # The provider reports a boolean only; no input IDs or number are inferred.
        self.reply = lambda _: httpx.Response(200, json={"ok": True, "result": False})
        self.assertIs(await self.tg.delete_messages(-43, [2, 5]), False)
        self.assertEqual(len(self.calls), 7)

    async def test_bounded_sequence_snapshot_and_no_trusted_len(self):
        observed = []
        class Unbounded(Sequence):
            def __len__(self):
                raise AssertionError("must not trust reported sequence length")
            def __getitem__(self, index):
                if index > 100:
                    raise AssertionError("must not inspect more than 101 entries")
                observed.append(index)
                return 42
        with self.assertRaises(ValueError):
            await self.tg.delete_messages(-43, Unbounded())
        self.assertEqual(observed, list(range(101)))
        self.assertEqual(self.calls, [])

        class Finite(Sequence):
            def __len__(self):
                raise AssertionError("must not query declared length")
            def __getitem__(self, index):
                return (2, 1, 2)[index]
        self.assertIs(await self.tg.delete_messages(-43, Finite()), True)
        self.assertEqual(self.calls[-1][-1]["message_ids"], [2, 1, 2])

    async def test_every_invalid_item_rejected_before_request(self):
        class IntSubclass(int):
            pass
        for ids, error in (
            ([], ValueError), (range(1, 102), ValueError), ([0], ValueError), ([-1], ValueError),
            ([2**63], ValueError), ([10**100], ValueError), ([True], TypeError), ([False], TypeError),
            ([1.0], TypeError), (["1"], TypeError), ([None], TypeError), ([IntSubclass(1)], TypeError),
            ([1, 2, False], TypeError), (["private\ud800"], TypeError), ("123", TypeError),
            (b"123", TypeError), (bytearray(b"12"), TypeError), (memoryview(b"12"), TypeError),
            ({1, 2}, TypeError), ({1: 2}, TypeError), (iter([1]), TypeError), (None, TypeError),
        ):
            with self.subTest(ids=ids), self.assertRaises(error) as caught:
                await self.tg.delete_messages(-43, ids)
            self.assertNotIn("private", str(caught.exception))
        self.assertEqual(self.calls, [])

    async def test_chat_target_validation_matches_single_delete(self):
        for chat in (False, True, 0, 2**52, -(2**52), None, [], 1.0, "", " ", "0", "-0000",
                     "https://example.invalid/private", " @name", "@", "@bad-name", "+1", "۱",
                     "١", "private\ud800", "1" * 65, "@a" + "b" * 32):
            for method, ids in ((self.tg.delete_messages, [1]), (self.tg.delete_message, 1)):
                with self.subTest(chat=chat), self.assertRaises((TypeError, ValueError)) as caught:
                    await method(chat, ids)
                self.assertNotIn("private", str(caught.exception))
        self.assertEqual(self.calls, [])

    async def test_bale_rejected_without_consuming_sequence_or_sending_fallback(self):
        class NeverInspect(Sequence):
            def __len__(self):
                raise AssertionError("Bale support must be checked first")
            def __getitem__(self, index):
                raise AssertionError("Bale support must be checked first")
        with self.assertRaisesRegex(ValueError, "only on Telegram"):
            await self.bale.delete_messages(-43, NeverInspect())
        class Legacy(bt.Bot):
            def __init__(self):
                pass
        with self.assertRaisesRegex(ValueError, "only on Telegram"):
            await Legacy().delete_messages(-43, NeverInspect())
        self.assertEqual(self.calls, [])

    async def test_non_boolean_result_and_ambiguous_or_invalid_json_never_replay(self):
        for value in (None, 0, 1, "true", [], {}, [True], {"deleted": 3}):
            self.reply = lambda _: httpx.Response(200, json={"ok": True, "result": value})
            before = len(self.calls)
            with self.subTest(value=value), self.assertRaisesRegex(bt.ResponseError, "boolean result"):
                await self.tg.delete_messages(-43, [2, 1])
            self.assertEqual(len(self.calls), before + 1)
        for body in (b'{"ok":true,"result":true,"result":false}',
                     b'{"ok":true,"ok":true,"result":true}', b'{"ok":true}', b'[]', b'PRIVATE_NOT_JSON'):
            self.reply = lambda _: httpx.Response(200, content=body)
            before = len(self.calls)
            with self.assertRaises(bt.ResponseError) as caught:
                await self.tg.delete_messages(-43, [2, 1])
            self.assertNotIn("PRIVATE", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
            self.assertEqual(len(self.calls), before + 1)

    async def test_transport_and_api_errors_have_no_replay_and_redact(self):
        for status, error_type in ((307, bt.ResponseError), (400, bt.APIError), (403, bt.APIError),
                                   (429, bt.APIError), (503, bt.APIError)):
            self.reply = lambda _: httpx.Response(status, headers={"Location": "https://redirect.invalid/private"},
                json={"ok": False, "error_code": status,
                      "description": "private token SYNTHETIC_TG", "parameters": {"retry_after": 5}})
            before = len(self.calls)
            with self.subTest(status=status), self.assertRaises(error_type) as caught:
                await self.tg.delete_messages(-43, [2, 1])
            self.assertEqual(len(self.calls), before + 1)
            error = caught.exception
            self.assertNotIn("private", str(error))
            self.assertNotIn("SYNTHETIC_TG", repr(error))
            self.assertIsNone(error.__context__)
            if isinstance(error, bt.APIError):
                self.assertEqual((error.status_code, error.error_code, error.retry_after), (status, status, 5))

        for exc, expected in ((httpx.ReadError, bt.NetworkError), (httpx.DecodingError, bt.ResponseError)):
            def failed(request):
                raise exc("private token SYNTHETIC_TG", request=request)
            self.reply = failed
            before = len(self.calls)
            with self.assertRaises(expected) as caught:
                await self.tg.delete_messages(-43, [2, 1])
            self.assertEqual(len(self.calls), before + 1)
            self.assertNotIn("private", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)

        def canceled(_):
            raise asyncio.CancelledError
        self.reply = canceled
        before = len(self.calls)
        with self.assertRaises(asyncio.CancelledError):
            await self.tg.delete_messages(-43, [2, 1])
        self.assertEqual(len(self.calls), before + 1)
        self.assertTrue(all(method == "deleteMessages" for _, _, method, _ in self.calls))

    async def test_existing_single_delete_and_transfer_order_rules_are_unchanged(self):
        self.assertIs(await self.tg.delete_message(-43, 9), True)
        self.assertIs(await self.bale.delete_message(-43, 9), True)
        self.assertEqual(self.calls, [
            ("POST", "api.telegram.org", "deleteMessage", {"chat_id": -43, "message_id": 9}),
            ("POST", "tapi.bale.ai", "deleteMessage", {"chat_id": -43, "message_id": 9}),
        ])
        for method in (self.tg.copy_messages, self.tg.forward_messages):
            for ids in ([3, 2], [2, 2]):
                with self.assertRaisesRegex(ValueError, "strictly increasing"):
                    await method(-43, 42, ids)
        self.assertEqual(len(self.calls), 2)
