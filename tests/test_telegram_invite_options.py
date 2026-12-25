"""Deferred synthetic Telegram additional-invite-link option fixtures."""
import json
import unittest
from unittest.mock import patch

import httpx

import batoon as bt


class TelegramInviteOptionsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.result = {"invite_link": "synthetic-not-an-actual-link"}

        def transport(request):
            self.calls.append((request.url.path.rsplit("/", 1)[-1],
                               json.loads(request.content), request.url.host))
            return httpx.Response(200, json={"ok": True, "result": self.result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    async def test_native_join_request_and_limited_members_explicit_wire(self):
        with patch("batoon.client.time", return_value=1000):
            result = await self.telegram.create_chat_invite_link(
                -42, name="دوره", expire_date=2000, creates_join_request=True,
            )
            self.assertEqual(result, self.result)
            await self.telegram.create_chat_invite_link(
                -42, name="", member_limit=99999, creates_join_request=False,
            )
        self.assertEqual(self.calls, [
            ("createChatInviteLink", {"chat_id": -42, "name": "دوره", "expire_date": 2000,
                                      "creates_join_request": True}, "api.telegram.org"),
            ("createChatInviteLink", {"chat_id": -42, "name": "", "member_limit": 99999,
                                      "creates_join_request": False}, "api.telegram.org"),
        ])

    async def test_default_and_raw_result_unchanged(self):
        self.result = "synthetic-opaque-result"
        self.assertEqual(await self.telegram.create_chat_invite_link(-42), self.result)
        self.assertEqual(await self.bale.create_chat_invite_link(-42), self.result)
        self.assertEqual(self.calls, [
            ("createChatInviteLink", {"chat_id": -42}, "api.telegram.org"),
            ("createChatInviteLink", {"chat_id": -42}, "tapi.bale.ai"),
        ])

    async def test_invalid_values_rejected_before_io(self):
        with patch("batoon.client.time", return_value=1000):
            for kwargs in (
                {"name": "x" * 33}, {"name": "private-value\ud800"}, {"name": True},
                {"expire_date": 1000}, {"expire_date": 0}, {"expire_date": True},
                {"expire_date": 2**63}, {"member_limit": 0}, {"member_limit": 100000},
                {"member_limit": True}, {"creates_join_request": 1},
                {"creates_join_request": True, "member_limit": 1},
            ):
                with self.assertRaises((ValueError, TypeError)) as caught:
                    await self.telegram.create_chat_invite_link(-42, **kwargs)
                self.assertNotIn("private-value", str(caught.exception))
            self.assertEqual(self.calls, [])
            await self.telegram.create_chat_invite_link(-42, member_limit=1, expire_date=1001)
        self.assertEqual(len(self.calls), 1)

    async def test_bale_explicit_additional_options_rejected_even_false_or_empty(self):
        for kwargs in ({"name": ""}, {"expire_date": 2000}, {"member_limit": 1},
                       {"creates_join_request": False}):
            with self.assertRaisesRegex(ValueError, "only for Telegram"):
                await self.bale.create_chat_invite_link(-42, **kwargs)
        self.assertEqual(self.calls, [])
