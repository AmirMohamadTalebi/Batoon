"""Deferred synthetic read-only native Telegram chat metadata fixtures."""
import unittest

import httpx

import batoon as bt


class TelegramChatInfoTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.profile = {
            "id": -10012345, "type": "supergroup", "linked_chat_id": -100999,
            "is_forum": True, "is_direct_messages": False,
            "available_reactions": [
                {"type": "emoji", "emoji": "👍"},
                {"type": "custom_emoji", "custom_emoji_id": "synthetic-custom"},
                {"type": "paid"},
            ],
        }

        def transport(request):
            self.calls.append((request.url.path.rsplit("/", 1)[-1], request.url.host))
            return httpx.Response(200, json={"ok": True, "result": self.profile})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    async def test_reported_chat_metadata_and_detached_reactions(self):
        chat = await self.telegram.get_chat("-010012345")
        self.assertEqual(chat.id, -10012345)
        self.assertEqual(chat.linked_chat_id, "-100999")
        self.assertIs(chat.is_forum, True)
        self.assertIs(chat.is_direct_messages, False)
        self.assertEqual(chat.available_reactions, (
            bt.ReactionType("emoji", emoji="👍"),
            bt.ReactionType("custom_emoji", custom_emoji_id="synthetic-custom"),
            bt.ReactionType("paid"),
        ))
        self.assertEqual(chat.raw, self.profile)
        chat.raw["available_reactions"][0]["emoji"] = "🔥"
        self.assertEqual(chat.available_reactions[0].emoji, "👍")
        direct = bt.ChatFullInfo.from_dict(self.profile)
        self.assertIsNone(direct.available_reactions)
        self.assertIsNone(direct.is_forum)
        self.assertIsNone((await self.bale.get_chat(-10012345)).available_reactions)
        self.assertEqual(self.calls, [("getChat", "api.telegram.org"), ("getChat", "tapi.bale.ai")])

    async def test_explicit_empty_distinct_from_unknown_or_malformed(self):
        self.profile["available_reactions"] = []
        self.assertEqual((await self.telegram.get_chat(-10012345)).available_reactions, ())
        for values in (None, {}, [{"type": "future"}],
                       [{"type": "emoji", "emoji": "unsupported"}],
                       [{"type": "custom_emoji", "custom_emoji_id": ""}],
                       [{"type": "emoji", "emoji": "👍"}] * 129):
            self.profile["available_reactions"] = values
            chat = await self.telegram.get_chat(-10012345)
            self.assertIsNone(chat.available_reactions)
            self.assertEqual(chat.raw["available_reactions"], values)
        del self.profile["available_reactions"]
        self.profile.update(is_forum=1, is_direct_messages="true")
        chat = await self.telegram.get_chat(-10012345)
        self.assertIsNone(chat.available_reactions)
        self.assertIsNone(chat.is_forum)
        self.assertIsNone(chat.is_direct_messages)

    async def test_invalid_native_chat_identity_and_numeric_string_mismatch(self):
        with self.assertRaisesRegex(bt.ResponseError, "requested chat"):
            await self.telegram.get_chat("-42")
        # Username cannot be compared to the reported numeric identity.
        self.assertEqual((await self.telegram.get_chat("@example")).id, -10012345)
        for id, kind in ((0, "supergroup"), (2**52, "supergroup"), (-2**52, "supergroup"),
                         (-10012345, "future")):
            self.profile.update(id=id, type=kind)
            with self.assertRaisesRegex(bt.ResponseError, "valid Telegram chat"):
                await self.telegram.get_chat("@example")
        # Existing Bale behavior, including unrecognized chat type, retained.
        self.assertEqual((await self.bale.get_chat("@example")).type, "future")
        self.assertEqual((await self.bale.get_chat("-42")).id, -10012345)
