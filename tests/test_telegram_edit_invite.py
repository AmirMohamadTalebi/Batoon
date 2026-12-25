"""Deferred synthetic explicit Telegram invite-link edits."""
import json
import unittest
from unittest.mock import patch

import httpx

import batoon as bt


class TelegramEditInviteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.failure = False
        self.result = {"invite_link": "synthetic-opaque-link"}

        def transport(request):
            self.calls.append((request.url.path.rsplit("/", 1)[-1],
                               json.loads(request.content), request.url.host))
            if self.failure:
                return httpx.Response(400, json={
                    "ok": False, "error_code": 400, "description": "private-link-name private-link",
                })
            return httpx.Response(200, json={"ok": True, "result": self.result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    async def test_native_wire_only_explicit_settings(self):
        with patch("batoon.client.time", return_value=1000):
            result = await self.telegram.edit_chat_invite_link(
                -42, "synthetic-link", name="", expire_date=2000, creates_join_request=True,
            )
            self.assertEqual(result, self.result)
            await self.telegram.edit_chat_invite_link(
                -42, "synthetic-link", member_limit=1, creates_join_request=False,
            )
        self.assertEqual(self.calls, [
            ("editChatInviteLink", {"chat_id": -42, "invite_link": "synthetic-link", "name": "",
                                    "expire_date": 2000, "creates_join_request": True}, "api.telegram.org"),
            ("editChatInviteLink", {"chat_id": -42, "invite_link": "synthetic-link", "member_limit": 1,
                                    "creates_join_request": False}, "api.telegram.org"),
        ])

    async def test_invalid_args_and_no_change_before_io(self):
        with patch("batoon.client.time", return_value=1000):
            for kwargs in (
                {}, {"expire_date": 0}, {"expire_date": 1000}, {"expire_date": True},
                {"member_limit": 0}, {"member_limit": True}, {"member_limit": 100000},
                {"creates_join_request": True, "member_limit": 1},
                {"creates_join_request": 1}, {"name": "x" * 33},
            ):
                with self.assertRaises((ValueError, TypeError)):
                    await self.telegram.edit_chat_invite_link(-42, "synthetic-link", **kwargs)
        for link in ("", " ", "private-link\ud800", "x" * 4097, True):
            with self.assertRaises((ValueError, TypeError)) as caught:
                await self.telegram.edit_chat_invite_link(-42, link, name="example")
            self.assertNotIn("private-link", str(caught.exception))
        for chat in (0, "0", "-00", "+0", False, ""):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.edit_chat_invite_link(chat, "synthetic-link", name="example")
        with self.assertRaisesRegex(ValueError, "only for Telegram"):
            await self.bale.edit_chat_invite_link(-42, "synthetic-link", name="")
        self.assertEqual(self.calls, [])

    async def test_remote_failure_redacted_no_retry(self):
        self.failure = True
        with self.assertRaises(bt.APIError) as caught:
            await self.telegram.edit_chat_invite_link(-42, "private-link", name="private-link-name")
        self.assertNotIn("private-link", str(caught.exception))
        self.assertEqual(len(self.calls), 1)
