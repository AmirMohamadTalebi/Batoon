"""Deferred synthetic explicit Telegram reaction request fixtures."""
import json
import unittest

import httpx

import batoon as bt


class TelegramReactionSetTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.result = True

        def transport(request):
            self.calls.append((request.url.path.rsplit("/", 1)[-1],
                               json.loads(request.content), request.url.host))
            return httpx.Response(200, json={"ok": True, "result": self.result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    def message(self, bot=None):
        return bt.Message.from_dict(self.telegram if bot is None else bot, {
            "message_id": 8, "chat": {"id": -10012345, "type": "supergroup"}, "text": "synthetic",
        })

    async def test_native_explicit_reaction_and_clear_wire(self):
        self.assertIs(await self.telegram.set_message_reaction(-10012345, 8, "👍", is_big=True), True)
        self.result = False
        self.assertIs(await self.telegram.set_message_reaction(-10012345, 8, None), False)
        self.assertEqual(self.calls, [
            ("setMessageReaction", {"chat_id": -10012345, "message_id": 8,
                                    "reaction": [{"type": "emoji", "emoji": "👍"}],
                                    "is_big": True}, "api.telegram.org"),
            ("setMessageReaction", {"chat_id": -10012345, "message_id": 8,
                                    "reaction": [], "is_big": False}, "api.telegram.org"),
        ])

    async def test_bound_reaction_does_not_mutate_message_snapshot(self):
        message = self.message()
        previous = dict(message.raw)
        await message.set_reaction("❤️")
        await message.set_reaction(None)
        self.assertEqual(message.raw, previous)
        self.assertEqual(self.calls[0][1]["reaction"], [{"type": "emoji", "emoji": "❤️"}])
        self.assertEqual(self.calls[1][1]["reaction"], [])

    async def test_explicit_invalid_values_and_special_context_before_io(self):
        for emoji in ("unsupported-private-value", "", "👍🔥", {"type": "paid"}, True):
            with self.assertRaises((ValueError, TypeError)) as caught:
                await self.telegram.set_message_reaction(-10012345, 8, emoji)
            self.assertNotIn("private-value", str(caught.exception))
        for chat in (0, "0", "-00", "+0", False, ""):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.set_message_reaction(chat, 8, "👍")
        for mid in (0, -8, True, "8"):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.set_message_reaction(-10012345, mid, "👍")
        with self.assertRaises(TypeError):
            await self.telegram.set_message_reaction(-10012345, 8, "👍", is_big=1)
        with self.assertRaises(ValueError):
            await self.telegram.set_message_reaction(-10012345, 8, None, is_big=True)
        with self.assertRaisesRegex(ValueError, "only for Telegram"):
            await self.bale.set_message_reaction(-10012345, 8, "👍")
        with self.assertRaisesRegex(ValueError, "only for Telegram"):
            await self.message(self.bale).set_reaction("👍")
        for key in ("business_connection_id", "guest_query_id", "direct_messages_topic_id"):
            message = self.message()
            message.raw[key] = "synthetic"
            with self.assertRaisesRegex(ValueError, "ordinary Telegram chat"):
                await message.set_reaction("👍")
        message = self.message()
        message.raw["message_id"] = 9
        with self.assertRaisesRegex(ValueError, "inconsistent Telegram identifiers"):
            await message.set_reaction("👍")
        self.assertEqual(self.calls, [])

    async def test_nonboolean_result_does_not_retry(self):
        self.result = 1
        with self.assertRaisesRegex(bt.ResponseError, "boolean"):
            await self.telegram.set_message_reaction(-10012345, 8, "👍")
        self.assertEqual(len(self.calls), 1)
