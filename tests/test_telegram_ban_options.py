"""Deferred offline regressions for explicit Telegram ban options."""
import json
import unittest
from unittest.mock import patch

import batoon as bt
import httpx
from test_offline_network import block_external_network


NOW = 1_800_000_000


class TelegramBanOptionsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.posts = []
        self.result = True
        self.chat_result = {"id": -10042, "type": "supergroup", "username": "example"}

        def fake_api(request):
            method = request.url.path.rsplit("/", 1)[-1]
            self.posts.append((request.url.host, method, json.loads(request.content)))
            result = self.chat_result if method == "getChat" else self.result
            return httpx.Response(200, json={"ok": True, "result": result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=http)

    async def test_native_default_and_explicit_wire_options(self):
        self.assertTrue(await self.telegram.ban_chat_member(-10042, 7))
        self.assertEqual(self.posts[-1], ("api.telegram.org", "banChatMember", {"chat_id": -10042, "user_id": 7}))
        self.assertTrue(await self.telegram.ban_chat_member(-10042, 7, until_date=None, revoke_messages=None))
        self.assertEqual(self.posts[-1][2], {"chat_id": -10042, "user_id": 7})
        with patch("batoon.client.time", return_value=NOW):
            for flag in (True, False):
                self.assertTrue(await self.telegram.ban_chat_member("@example", 7, until_date=NOW+3600,
                                                                     revoke_messages=flag))
                self.assertEqual(self.posts[-2], ("api.telegram.org", "getChat", {"chat_id": "@example"}))
                self.assertEqual(self.posts[-1][2], {"chat_id": -10042, "user_id": 7,
                                                     "until_date": NOW+3600, "revoke_messages": flag})
        # Boolean False is submitted as requested, not proof the service retained history.
        await self.telegram.ban_chat_member(-10042, 7, revoke_messages=False)
        self.assertIs(self.posts[-1][2]["revoke_messages"], False)
        self.assertNotIn("until_date", self.posts[-1][2])

    async def test_indefinite_ambiguity_invalid_ids_and_flags_reject_before_io(self):
        for chat in (0, True, "", "0", "03", "https://example.invalid", 2**52):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.ban_chat_member(chat, 7)
        for user in (True, 0, -1, "7", 2**52):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.ban_chat_member(-10042, user)
        for flag in (0, 1, "true", [], {}):
            with self.assertRaisesRegex(TypeError, "boolean"):
                await self.telegram.ban_chat_member(-10042, 7, revoke_messages=flag)
        with patch("batoon.client.time", return_value=NOW):
            for expiration in (0, -1, True, NOW-1, NOW+29, NOW+59, NOW+366*86400-59,
                               NOW+367*86400, NOW+60.0, str(NOW+3600)):
                with self.assertRaises((ValueError, TypeError)):
                    await self.telegram.ban_chat_member(-10042, 7, until_date=expiration)
            self.assertEqual(self.posts, [])
            for expiration in (NOW+60, NOW+366*86400-60):
                await self.telegram.ban_chat_member(-10042, 7, until_date=expiration)
                self.assertEqual(self.posts[-1][2]["until_date"], expiration)

    async def test_finite_ban_never_mutates_unverified_or_unsupported_target(self):
        for result in ({"id": -10042, "type": "group"}, {"id": -10042, "type": "private"},
                       {"id": -10043, "type": "supergroup"}, {"id": 0, "type": "channel"},
                       {"id": True, "type": "channel"}, {"id": -10042, "type": "unknown"},
                       {"id": -10042, "type": "supergroup", "is_direct_messages": True}, None):
            self.chat_result = result
            with patch("batoon.client.time", return_value=NOW):
                with self.assertRaises((ValueError, bt.ResponseError)):
                    await self.telegram.ban_chat_member(-10042, 7, until_date=NOW+3600)
            self.assertEqual(self.posts[-1][1], "getChat")
        self.assertEqual(len(self.posts), 8)
        self.chat_result = {"id": -10042, "type": "channel"}
        with patch("batoon.client.time", side_effect=[NOW, NOW+3550]):
            with self.assertRaisesRegex(ValueError, "until_date"):
                await self.telegram.ban_chat_member("@example", 7, until_date=NOW+3600)
        self.assertEqual(self.posts[-1], ("api.telegram.org", "getChat", {"chat_id": "@example"}))
        self.assertEqual(len(self.posts), 9)

    async def test_bale_unchanged_raw_escape_and_no_retry_on_bad_receipt(self):
        for opts in ({"until_date": NOW+3600}, {"revoke_messages": True}, {"revoke_messages": False}):
            with self.assertRaisesRegex(TypeError, "only on Telegram"):
                await self.bale.ban_chat_member(-10042, 7, **opts)
        self.assertEqual(self.posts, [])
        self.assertTrue(await self.bale.ban_chat_member(-10042, 7))
        self.assertEqual(self.posts[-1], ("tapi.bale.ai", "banChatMember", {"chat_id": -10042, "user_id": 7}))
        self.result = False
        self.assertIs(await self.telegram.ban_chat_member(-10042, 7, revoke_messages=False), False)
        for malformed in (1, "true", {}, None):
            self.result = malformed
            with self.assertRaises(bt.ResponseError):
                await self.telegram.ban_chat_member(-10042, 7, revoke_messages=True)
        self.assertEqual(len(self.posts), 6)
        self.result = True
        await self.telegram.call("banChatMember", chat_id=-10042, user_id=7, until_date=0)
        self.assertEqual(self.posts[-1][2]["until_date"], 0)
