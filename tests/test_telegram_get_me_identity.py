"""Deferred synthetic typed Telegram getMe identity/settings fixtures."""
import unittest

import httpx

import batoon as bt


class TelegramGetMeIdentityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.profile = {
            "id": 2**52 - 1, "is_bot": True, "first_name": "Synthetic",
            "can_read_all_group_messages": False, "supports_inline_queries": True,
        }

        def transport(request):
            self.calls.append((request.url.path.rsplit("/", 1)[-1], request.url.host))
            return httpx.Response(200, json={"ok": True, "result": self.profile})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    async def test_native_reported_getme_flags_and_raw_preservation(self):
        user = await self.telegram.get_me_user()
        self.assertEqual(user.id, 2**52 - 1)
        self.assertIs(user.can_read_all_group_messages, False)
        self.assertIs(user.supports_inline_queries, True)
        self.assertEqual(user.raw, self.profile)
        ordinary = bt.User.from_dict(self.profile)
        self.assertIsNone(ordinary.can_read_all_group_messages)
        self.assertIsNone(ordinary.supports_inline_queries)
        self.assertIsNone((await self.bale.get_me_user()).supports_inline_queries)
        self.assertEqual(self.calls, [("getMe", "api.telegram.org"), ("getMe", "tapi.bale.ai")])

    async def test_missing_or_malformed_reported_flags_remain_unknown(self):
        for value in (None, 1, "true", [], "private-value"):
            self.profile["can_read_all_group_messages"] = value
            self.profile["supports_inline_queries"] = value
            user = await self.telegram.get_me_user()
            self.assertIsNone(user.can_read_all_group_messages)
            self.assertIsNone(user.supports_inline_queries)
            self.assertEqual(user.raw["supports_inline_queries"], value)
        del self.profile["can_read_all_group_messages"]
        del self.profile["supports_inline_queries"]
        user = await self.telegram.get_me_user()
        self.assertIsNone(user.can_read_all_group_messages)
        self.assertIsNone(user.supports_inline_queries)

    async def test_nonbot_and_oversized_native_identity_refused_not_raw(self):
        self.profile["is_bot"] = False
        with self.assertRaisesRegex(bt.ResponseError, "valid Telegram bot identity"):
            await self.telegram.get_me_user()
        self.assertIs((await self.telegram.get_me())["is_bot"], False)
        self.assertIs((await self.bale.get_me_user()).is_bot, False)
        self.profile.update(is_bot=True, id=2**52)
        with self.assertRaisesRegex(bt.ResponseError, "valid Telegram bot identity"):
            await self.telegram.get_me_user()
        self.assertEqual((await self.bale.get_me_user()).id, 2**52)
        self.assertEqual(len(self.calls), 5)
