"""Deferred, mock-only checks of explicit Telegram aggregate reaction events."""
from dataclasses import FrozenInstanceError, replace
from itertools import islice
import unittest
from unittest.mock import patch

import httpx
import batoon as bt


def reaction(**extra):
    return {"chat": {"id": -42, "type": "supergroup"}, "message_id": 9, "date": 123,
            "reactions": [{"type": {"type": "emoji", "emoji": "👍"}, "total_count": 5},
                          {"type": {"type": "custom_emoji", "custom_emoji_id": "SYNTHETIC_CUSTOM"}, "total_count": 0},
                          {"type": {"type": "paid"}, "total_count": 7}], **extra}


class TelegramMessageReactionCountTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("reaction count inspection must not send requests")
        ), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)
        self.app = bt.App(self.telegram)
        self.foreign = bt.App(bt.Bot("11:OTHER_SYNTHETIC", http_client=client, platform="telegram"))

    async def test_reported_aggregate_detached_private_no_actor_or_total_inference(self):
        data = reaction(user={"id": 71})
        raw = {"update_id": 1, "message_reaction_count": data}
        update = self.app.parse_update(raw)
        report = update.telegram_message_reaction_count()
        self.assertEqual(update.kind, "unknown")
        self.assertIsNone(update.context())
        self.assertEqual(report, bt.MessageReactionCounts(-42, 9, 123, (
            bt.ReactionCount(bt.ReactionType("emoji", emoji="👍"), 5),
            bt.ReactionCount(bt.ReactionType("custom_emoji", custom_emoji_id="SYNTHETIC_CUSTOM"), 0),
            bt.ReactionCount(bt.ReactionType("paid"), 7),)))
        self.assertEqual(repr(report), "MessageReactionCounts()")
        self.assertEqual(repr(report.reactions[1]), "ReactionCount()")
        self.assertFalse(hasattr(report, "user"))
        self.assertFalse(hasattr(report, "actor_chat"))
        self.assertIs(update.raw["message_reaction_count"], data)
        data["reactions"][0]["total_count"] = 99
        self.assertEqual(report.reactions[0].total_count, 5)
        with self.assertRaises(FrozenInstanceError):
            report.message_id = 1
        self.assertEqual(self.app.parse_update({"update_id": 1, "message_reaction_count": reaction(reactions=[])}).telegram_message_reaction_count().reactions, ())

    async def test_same_owner_unknown_handler_and_original_lane(self):
        raw = {"update_id": 1, "message_reaction_count": reaction()}
        update = self.app.parse_update(raw)
        self.assertIsNone(bt.Update(1, None, raw).telegram_message_reaction_count())
        self.assertIsNone(replace(update).telegram_message_reaction_count())
        self.assertIsNone(bt.Update.from_dict(self.bale, raw).telegram_message_reaction_count())
        with self.assertRaisesRegex(ValueError, "different Bot instance"):
            await self.foreign.dispatch(update)
        seen = []
        @self.app.on_unknown_update()
        async def handler(event):
            seen.append(event.telegram_message_reaction_count())
            self.assertIsNone(event.telegram_message_reaction())
        await self.app.dispatch(update)
        self.assertEqual(len(seen), 1)
        self.assertIsNotNone(seen[0])
        raw["update_id"] = 2
        self.assertIsNone(update.telegram_message_reaction_count())
        raw["update_id"] = 1
        raw["message_reaction"] = {}
        self.assertIsNone(update.telegram_message_reaction_count())
        del raw["message_reaction_count"]
        self.assertIsNone(update.telegram_message_reaction())

    async def test_malformed_and_unknown_types_and_bounded_growth(self):
        for fields in ({"message_id": True}, {"message_id": 0}, {"date": 0}, {"chat": {"id": 0}},
                       {"reactions": ()}, {"reactions": [{"type": {"type": "paid"}, "total_count": 1}]*129}):
            update = self.app.parse_update({"update_id": 1, "message_reaction_count": reaction(**fields)})
            self.assertIsNone(update.telegram_message_reaction_count())
        for marker in (None, {}, {"type": {"type": "future"}, "total_count": 1},
                       {"type": {"type": "paid"}, "total_count": True},
                       {"type": {"type": "paid"}, "total_count": -1},
                       {"type": {"type": "paid"}, "total_count": 2**63}):
            data = reaction(reactions=[marker])
            update = self.app.parse_update({"update_id": 1, "message_reaction_count": data})
            self.assertIsNone(update.telegram_message_reaction_count())
            self.assertIs(update.raw["message_reaction_count"], data)
        data = reaction(reactions=[{"type": {"type": "paid"}, "total_count": 1}]*128)
        update = self.app.parse_update({"update_id": 1, "message_reaction_count": data})
        self.assertEqual(len(update.telegram_message_reaction_count().reactions), 128)
        def grow(values, limit):
            values.append({"type": {"type": "paid"}, "total_count": 1})
            return islice(values, limit)
        with patch("batoon.models.islice", side_effect=grow):
            self.assertIsNone(update.telegram_message_reaction_count())
