"""Deferred, mock-only checks of reported dice values (no generation or I/O)."""
from dataclasses import FrozenInstanceError
import unittest

import httpx
import batoon as bt


class TelegramDiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("dice inspection must not send requests")
        ), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)

    def message(self, bot, **extra):
        return bt.Message.from_dict(bot, {"message_id": 7, "chat": {"id": 42}, **extra})

    async def test_documented_emoji_ranges_and_private_immutable_report(self):
        for emoji, maximum in (("🎲", 6), ("🎯", 6), ("🎳", 6), ("🏀", 5), ("⚽", 5), ("🎰", 64)):
            for value in (1, maximum):
                raw = {"emoji": emoji, "value": value}
                message = self.message(self.telegram, dice=raw)
                self.assertEqual(message.dice, bt.Dice(emoji, value))
                self.assertEqual(repr(message.dice), "Dice()")
                self.assertTrue(bt.filters.dice.matches(message))
                self.assertIs(message.raw["dice"], raw)
            message = self.message(self.telegram, dice={"emoji": emoji, "value": maximum + 1})
            self.assertIsNone(message.dice)
            self.assertFalse(bt.filters.dice.matches(message))
        with self.assertRaises(FrozenInstanceError):
            bt.Dice("🎲", 1).value = 2

    async def test_unknown_or_malformed_result_remains_only_in_raw(self):
        class HostileString(str):
            def __hash__(self):
                raise AssertionError("custom string hashed")

        for raw in (None, {}, [], "dice", {"emoji": "future", "value": 1},
                    {"emoji": "🎲"}, {"emoji": "🎲", "value": 0},
                    {"emoji": "🎲", "value": -1}, {"emoji": "🎲", "value": True},
                    {"emoji": "🎲", "value": 1.0}, {"emoji": "🎲", "value": "1"},
                    {"emoji": HostileString("🎲"), "value": 1}, {"emoji": [], "value": 1}):
            message = self.message(self.telegram, dice=raw)
            self.assertIsNone(message.dice)
            self.assertFalse(bt.filters.dice.matches(message))
            self.assertIs(message.raw["dice"], raw)
        self.assertIsNone(self.message(self.telegram).dice)
        message = self.message(self.bale, dice={"emoji": "🎲", "value": 1})
        self.assertIsNone(message.dice)
        self.assertFalse(bt.filters.dice.matches(message))

    async def test_hostile_mapping_keys_do_not_run_lookup_hooks(self):
        class HostileKey:
            def __hash__(self):
                return hash("emoji")

            def __eq__(self, other):
                raise AssertionError("custom key compared")

        raw = {"dice": {HostileKey(): "🎲", "value": 1}}
        message = bt.Message(7, bt.Chat(42), None, raw, self.telegram)
        self.assertIsNone(message.dice)
        self.assertFalse(bt.filters.dice.matches(message))
