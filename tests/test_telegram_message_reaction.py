"""Deferred, mock-only checks of explicit Telegram message reaction events."""
from dataclasses import FrozenInstanceError, replace
import unittest

import httpx
import batoon as bt


def reaction(**extra):
    return {"chat": {"id": -42, "type": "supergroup"}, "message_id": 9, "date": 123,
            "user": {"id": 71, "first_name": "SYNTHETIC_USER", "is_bot": False},
            "old_reaction": [{"type": "emoji", "emoji": "👍"}],
            "new_reaction": [{"type": "emoji", "emoji": "❤️"},
                             {"type": "custom_emoji", "custom_emoji_id": "SYNTHETIC_CUSTOM"},
                             {"type": "paid"}], **extra}


class TelegramMessageReactionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("reaction inspection must not send requests")
        ), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)
        self.app = bt.App(self.telegram)
        self.foreign = bt.App(bt.Bot("11:OTHER_SYNTHETIC", http_client=client, platform="telegram"))

    async def test_reported_change_detached_private_and_paid_marker_only(self):
        data = reaction()
        raw = {"update_id": 1, "message_reaction": data}
        update = self.app.parse_update(raw)
        report = update.telegram_message_reaction()
        self.assertEqual(update.kind, "unknown")
        self.assertIsNone(update.context())
        self.assertEqual(report, bt.MessageReactionChange(-42, 9, 123, (bt.ReactionType("emoji", emoji="👍"),), (
            bt.ReactionType("emoji", emoji="❤️"), bt.ReactionType("custom_emoji", custom_emoji_id="SYNTHETIC_CUSTOM"),
            bt.ReactionType("paid"),), user=bt.User(71, "SYNTHETIC_USER", False)))
        self.assertEqual(repr(report), "MessageReactionChange()")
        self.assertEqual(repr(report.new_reaction[1]), "ReactionType()")
        self.assertIs(update.raw["message_reaction"], data)
        data["user"]["first_name"] = "Changed"
        data["old_reaction"][0]["emoji"] = "👎"
        self.assertEqual(report.user.first_name, "SYNTHETIC_USER")
        self.assertEqual(report.old_reaction[0].emoji, "👍")
        with self.assertRaises(FrozenInstanceError):
            report.message_id = 1
        anonymous = reaction(old_reaction=[], new_reaction=[], actor_chat={"id": -44, "type": "channel"})
        del anonymous["user"]
        report = self.app.parse_update({"update_id": 1, "message_reaction": anonymous}).telegram_message_reaction()
        self.assertIsNone(report.user)
        self.assertEqual(report.actor_chat.id, -44)
        self.assertEqual((report.old_reaction, report.new_reaction), ((), ()))

    async def test_same_owner_unknown_handler_and_original_lane(self):
        raw = {"update_id": 1, "message_reaction": reaction()}
        update = self.app.parse_update(raw)
        self.assertIsNone(bt.Update(1, None, raw).telegram_message_reaction())
        self.assertIsNone(replace(update).telegram_message_reaction())
        self.assertIsNone(bt.Update.from_dict(self.bale, raw).telegram_message_reaction())
        with self.assertRaisesRegex(ValueError, "different Bot instance"):
            await self.foreign.dispatch(update)
        seen = []
        @self.app.on_unknown_update()
        async def handler(event):
            seen.append(event.telegram_message_reaction())
        await self.app.dispatch(update)
        self.assertEqual(len(seen), 1)
        self.assertIsNotNone(seen[0])
        raw["update_id"] = 2
        self.assertIsNone(update.telegram_message_reaction())
        raw["update_id"] = 1
        raw["inline_query"] = {}
        self.assertIsNone(update.telegram_message_reaction())
        del raw["message_reaction"]
        self.assertIsNone(update.telegram_inline_query())

    async def test_malformed_and_unknown_types_fail_closed_without_raw_loss(self):
        for fields in ({"message_id": True}, {"message_id": 0}, {"date": 0}, {"chat": {"id": 0}},
                       {"user": None}, {"actor_chat": {"id": -44, "type": "channel"}},
                       {"old_reaction": ()}, {"old_reaction": [{"type": "paid"}]*129}):
            data = reaction(**fields)
            update = self.app.parse_update({"update_id": 1, "message_reaction": data})
            self.assertIsNone(update.telegram_message_reaction())
            self.assertIs(update.raw["message_reaction"], data)
        for marker in (None, {}, {"type": "future"}, {"type": "emoji", "emoji": "word"},
                       {"type": "emoji", "emoji": True}, {"type": "emoji", "emoji": "👍", "custom_emoji_id": None},
                       {"type": "custom_emoji", "custom_emoji_id": ""}, {"type": "custom_emoji", "custom_emoji_id": True},
                       {"type": "paid", "emoji": "👍"}):
            data = reaction(new_reaction=[marker])
            update = self.app.parse_update({"update_id": 1, "message_reaction": data})
            self.assertIsNone(update.telegram_message_reaction())
            self.assertIs(update.raw["message_reaction"], data)
