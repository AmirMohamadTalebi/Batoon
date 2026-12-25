"""Deferred offline regressions for explicit Telegram dice-animation sending."""
import json
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class TelegramDiceSendTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.posts = []
        self.override = {}
        self.values = {"🎲": 6, "🎯": 6, "🎳": 6, "🏀": 5, "⚽": 5, "🎰": 64}

        def fake_api(request):
            body = json.loads(request.content)
            self.posts.append((request.url.host, request.url.path.rsplit("/", 1)[-1], body))
            emoji = body.get("emoji", "🎲")
            result = {"message_id": 25, "chat": {"id": 42, "type": "private"},
                      "dice": {"emoji": emoji, "value": self.values.get(emoji, 1)}}
            if "message_thread_id" in body:
                result["message_thread_id"] = body["message_thread_id"]
            result.update(self.override)
            return httpx.Response(200, json={"ok": True, "result": result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=http)

    @staticmethod
    def message(bot, **fields):
        return bt.Message.from_dict(bot, {"message_id": 12, "chat": {"id": 42, "type": "private"}, **fields})

    async def test_six_animations_report_provider_results_and_no_local_roll(self):
        for emoji, value in self.values.items():
            sent = await self.telegram.send_dice(42, emoji)
            self.assertEqual(sent.dice, bt.Dice(emoji, value))
            self.assertEqual(self.posts[-1], ("api.telegram.org", "sendDice", {"chat_id": 42, "emoji": emoji}))
        self.assertEqual((await self.telegram.send_dice(42)).dice, bt.Dice("🎲", 6))

    async def test_explicit_and_inherited_topics_with_only_explicit_quotes(self):
        await self.telegram.send_dice(42, "⚽", message_thread_id=9, reply_to_message_id=12)
        self.assertEqual(self.posts[-1][2], {"chat_id": 42, "emoji": "⚽", "message_thread_id": 9,
                                             "reply_parameters": {"message_id": 12}})
        message = self.message(self.telegram, message_thread_id=7, is_topic_message=True)
        sent = await message.answer_dice("🎯")
        self.assertEqual(sent.message_thread_id, 7)
        self.assertEqual(self.posts[-1][2], {"chat_id": 42, "emoji": "🎯", "message_thread_id": 7})
        await message.reply_dice()
        self.assertEqual(self.posts[-1][2], {"chat_id": 42, "emoji": "🎲", "message_thread_id": 7,
                                             "reply_parameters": {"message_id": 12}})

    async def test_invalid_or_unsupported_inputs_fail_before_io(self):
        class TextSubclass(str):
            pass

        for value in (False, None, 1, [], "", "🎲 ", "🎲\ufe0f", TextSubclass("🎲")):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.send_dice(42, value)
        for field in ("message_thread_id", "reply_to_message_id"):
            for value in (True, 0, -1, "7", 1.0):
                with self.assertRaises((ValueError, TypeError)):
                    await self.telegram.send_dice(42, **{field: value})
        for chat in (0, "0", "-00", True, None):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.send_dice(chat)
        with self.assertRaisesRegex(ValueError, "only for Telegram"):
            await self.bale.send_dice(42)
        with self.assertRaisesRegex(ValueError, "only for Telegram"):
            await self.message(self.bale).reply_dice()
        for fields in ({"is_topic_message": True}, {"message_thread_id": 0},
                       {"guest_query_id": "special"}, {"receiver_user": {"id": 7}}):
            message = self.message(self.telegram, **fields)
            with self.assertRaises((ValueError, TypeError)):
                await message.answer_dice()
        with self.assertRaisesRegex(ValueError, "positive message ID"):
            await self.message(self.telegram, message_id=0).reply_dice()
        self.assertEqual(self.posts, [])

    async def test_bad_receipts_fail_without_retry_raw_escape_remains(self):
        for fields in (
            {"dice": {"emoji": "🎯", "value": 1}}, {"dice": {"emoji": "🎲", "value": True}},
            {"dice": {"emoji": "🎲", "value": 0}}, {"dice": {"emoji": "🎲", "value": 7}},
            {"dice": None}, {"chat": {"id": 43}}, {"ephemeral_message_id": 7},
            {"message_thread_id": 8},
        ):
            self.override = fields
            with self.assertRaises(bt.ResponseError):
                await self.telegram.send_dice(42, message_thread_id=9)
        self.assertEqual(len(self.posts), 8)
        self.override = {}
        await self.telegram.call("sendDice", chat_id=42, emoji="unknown")
        self.assertEqual(self.posts[-1][2]["emoji"], "unknown")
