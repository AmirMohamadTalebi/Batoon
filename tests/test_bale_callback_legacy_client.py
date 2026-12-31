"""Bale's reported legacy callback client hint is local and tri-state."""
from dataclasses import replace
import json
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt
from test_offline_network import block_external_network


class BaleCallbackLegacyClientTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.requests = []

        def serve(request):
            self.requests.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": True})

        http = httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bale = bt.Bot("SYNTHETIC-BALE", http_client=http)
        self.telegram = bt.Bot("SYNTHETIC-TG", http_client=http, platform="telegram")

    async def test_only_ascii_prefix_matches_for_bale(self):
        for prefix, expected in (
            ("1", True), ("1-private", True), ("10", True), ("2", False),
            ("-1", False), ("Q1", False), ("۱", False), ("١", False), ("１", False),
        ):
            with self.subTest(prefix=prefix):
                self.assertIs(bt.CallbackQuery.from_dict(self.bale, {"id": prefix}).bale_legacy_answer_client, expected)
                self.assertIsNone(bt.CallbackQuery.from_dict(self.telegram, {"id": prefix}).bale_legacy_answer_client)
        self.assertEqual(self.requests, [])

    async def test_missing_malformed_mismatch_and_non_native_are_unknown(self):
        class Spoof(str):
            def __eq__(self, other):
                raise AssertionError("must not run custom equality")

        class SpoofRaw(dict):
            pass

        for callback in (
            bt.CallbackQuery("1", None, {}, self.bale),
            bt.CallbackQuery("1", None, {"id": "2"}, self.bale),
            bt.CallbackQuery("1", None, {"id": True}, self.bale),
            bt.CallbackQuery("1", None, {"id": Spoof("1")}, self.bale),
            bt.CallbackQuery(Spoof("1"), None, {"id": "1"}, self.bale),
            bt.CallbackQuery("1", None, SpoofRaw(id="1"), self.bale),
            bt.CallbackQuery("1", None, {"id": "1", False: "ambiguous"}, self.bale),
            bt.CallbackQuery("1", None, {"id": "1"}, AsyncMock(spec=bt.Bot)),
            bt.CallbackQuery(" ", None, {"id": " "}, self.bale),
            bt.CallbackQuery("1\ud800", None, {"id": "1\ud800"}, self.bale),
        ):
            self.assertIsNone(callback.bale_legacy_answer_client)
        self.assertEqual(self.requests, [])

    async def test_hint_neither_sends_nor_suppresses_a_later_answer(self):
        orig = bt.CallbackQuery.from_dict(self.bale, {"id": "1-demo", "data": "2-no-fallback"})
        changed = replace(orig, id="2-mismatch")
        self.assertIsNone(changed.bale_legacy_answer_client)
        self.assertIs(orig.bale_legacy_answer_client, True)
        self.assertEqual(self.requests, [])
        self.assertIs(await orig.answer("OK", show_alert=True), True)
        self.assertEqual(self.requests, [("answerCallbackQuery", {
            "callback_query_id": "1-demo", "text": "OK", "show_alert": True,
        })])
