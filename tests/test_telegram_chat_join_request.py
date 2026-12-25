"""Deferred, mock-only checks of explicit Telegram join-request inspection."""
from dataclasses import FrozenInstanceError, replace
import unittest

import httpx
import batoon as bt


def request(**extra):
    return {"chat": {"id": -42, "type": "supergroup"}, "from": {
        "id": 71, "first_name": "SYNTHETIC_USER", "is_bot": False,
    }, "date": 123, "user_chat_id": 987654, "bio": "Synthetic bio", **extra}


class TelegramJoinRequestTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("join request inspection must not send requests")
        ), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)
        self.app = bt.App(self.telegram)
        self.foreign = bt.App(bt.Bot("11:OTHER_SYNTHETIC", http_client=client, platform="telegram"))

    async def test_reported_request_detached_and_private(self):
        data = request(invite_link={"invite_link": "SYNTHETIC_SECRET"}, query_id="SECRET_QUERY")
        raw = {"update_id": 1, "chat_join_request": data}
        update = self.app.parse_update(raw)
        report = update.telegram_chat_join_request()
        self.assertEqual(update.kind, "unknown")
        self.assertIsNone(update.context())
        self.assertEqual(report, bt.ChatJoinRequest(-42, bt.User(71, "SYNTHETIC_USER", False),
                                                   123, 987654, bio="Synthetic bio"))
        self.assertEqual(report.user_id, 71)
        self.assertNotEqual(report.user_chat_id, report.user_id)
        self.assertEqual(repr(report), "ChatJoinRequest()")
        self.assertFalse(hasattr(report, "invite_link"))
        self.assertIs(update.raw["chat_join_request"], data)
        data["from"]["first_name"] = "Changed"
        self.assertEqual(report.user.first_name, "SYNTHETIC_USER")
        with self.assertRaises(FrozenInstanceError):
            report.user_chat_id = 71

    async def test_owner_lane_identity_and_explicit_unknown_handler(self):
        raw = {"update_id": 1, "chat_join_request": request()}
        update = self.app.parse_update(raw)
        self.assertIsNone(bt.Update(1, None, raw).telegram_chat_join_request())
        self.assertIsNone(replace(update).telegram_chat_join_request())
        self.assertIsNone(bt.Update.from_dict(self.bale, raw).telegram_chat_join_request())
        with self.assertRaisesRegex(ValueError, "different Bot instance"):
            await self.foreign.dispatch(update)
        seen = []
        @self.app.on_unknown_update()
        async def handler(event):
            seen.append(event.telegram_chat_join_request())
        await self.app.dispatch(update)
        self.assertEqual(len(seen), 1)
        self.assertIsNotNone(seen[0])
        raw["update_id"] = 2
        self.assertIsNone(update.telegram_chat_join_request())
        raw["update_id"] = 1
        raw["poll"] = {}
        self.assertIsNone(update.telegram_chat_join_request())
        del raw["chat_join_request"]
        self.assertIsNone(update.telegram_poll())

    async def test_required_metadata_and_optional_bio(self):
        cases = {"chat": ({"id": 0, "type": "group"}, {"id": -42, "type": "unknown"}),
                 "from": ({"id": True, "first_name": "Name", "is_bot": False}, {"id": 71}),
                 "date": (0, True, 1.0, -1),
                 "user_chat_id": (0, -1, True, "42", 1.0, 2**52)}
        for field, values in cases.items():
            for value in values:
                raw = {"update_id": 1, "chat_join_request": request(**{field: value})}
                self.assertIsNone(self.app.parse_update(raw).telegram_chat_join_request())
        for bio in (None, True, "", "\ud800", "x"*4097):
            report = self.app.parse_update({"update_id": 1, "chat_join_request": request(bio=bio)}).telegram_chat_join_request()
            self.assertIsNotNone(report)
            self.assertIsNone(report.bio)
        report = self.app.parse_update({"update_id": 1, "chat_join_request": request(bio="  About /\nme  ")}).telegram_chat_join_request()
        self.assertEqual(report.bio, "  About /\nme  ")
