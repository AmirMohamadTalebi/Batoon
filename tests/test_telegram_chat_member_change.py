"""Deferred, mock-only checks of explicit Telegram member-change reading."""
from dataclasses import FrozenInstanceError, replace
import unittest

import httpx
import batoon as bt


def member(status, user_id=73, **flags):
    return {"status": status, "user": {"id": user_id}, **flags}


def transition(**extra):
    return {"chat": {"id": -42, "type": "supergroup"}, "from": {
        "id": 71, "first_name": "SYNTHETIC_ACTOR", "is_bot": False,
    }, "date": 123, "old_chat_member": member("restricted", is_member=False),
        "new_chat_member": member("member"), **extra}


class TelegramMemberChangeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("member change inspection must not send requests")
        ), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)
        self.app = bt.App(self.telegram)
        self.foreign = bt.App(bt.Bot("11:OTHER_SYNTHETIC", http_client=client, platform="telegram"))

    async def test_reported_actor_target_and_membership_flags_without_inference(self):
        raw = {"update_id": 1, "chat_member": transition()}
        update = self.app.parse_update(raw)
        report = update.telegram_chat_member_change()
        self.assertEqual(update.kind, "unknown")
        self.assertIsNone(update.context())
        self.assertEqual(report, bt.ChatMemberChange(-42, bt.User(71, "SYNTHETIC_ACTOR", False), 73,
                                                    "restricted", "member", 123, old_is_member=False))
        self.assertIsNone(report.new_is_member)
        self.assertEqual(repr(report), "ChatMemberChange()")
        self.assertIsNone(update.telegram_chat_member_change(own_bot=True))
        raw["chat_member"]["from"]["first_name"] = "Changed"
        self.assertEqual(report.actor.first_name, "SYNTHETIC_ACTOR")
        with self.assertRaises(FrozenInstanceError):
            report.target_user_id = 1
        for status in ("creator", "administrator", "member", "restricted", "left", "kicked"):
            report = self.app.parse_update({"update_id": 1, "chat_member": transition(
                old_chat_member=member(status, is_member=True), new_chat_member=member(status, is_member=1),
            )}).telegram_chat_member_change()
            self.assertEqual((report.old_status, report.new_status), (status, status))
            self.assertIs(report.old_is_member, True)
            self.assertIsNone(report.new_is_member)

    async def test_own_lane_binding_and_unknown_handler(self):
        raw = {"update_id": 1, "my_chat_member": transition()}
        update = self.app.parse_update(raw)
        self.assertIsNone(update.telegram_chat_member_change())
        self.assertIsNotNone(update.telegram_chat_member_change(own_bot=True))
        self.assertIsNone(bt.Update(1, None, raw).telegram_chat_member_change(own_bot=True))
        self.assertIsNone(replace(update).telegram_chat_member_change(own_bot=True))
        self.assertIsNone(bt.Update.from_dict(self.bale, raw).telegram_chat_member_change(own_bot=True))
        with self.assertRaisesRegex(ValueError, "different Bot instance"):
            await self.foreign.dispatch(update)
        for value in (1, None, "true"):
            with self.assertRaises(TypeError):
                update.telegram_chat_member_change(own_bot=value)
        seen = []
        @self.app.on_unknown_update()
        async def handler(event):
            seen.append(event.telegram_chat_member_change(own_bot=True))
        await self.app.dispatch(update)
        self.assertEqual(len(seen), 1)
        self.assertIsNotNone(seen[0])
        raw["update_id"] = 2
        self.assertIsNone(update.telegram_chat_member_change(own_bot=True))
        raw["update_id"] = 1
        raw["chat_member"] = transition()
        self.assertIsNone(update.telegram_chat_member_change())
        self.assertIsNone(update.telegram_chat_member_change(own_bot=True))
        del raw["my_chat_member"]
        self.assertIsNone(update.telegram_chat_member_change())

    async def test_invalid_metadata_and_target_mismatch_fail_closed(self):
        cases = {"chat": ({"id": 0, "type": "group"}, {"id": -42, "type": "unknown"}),
                 "from": ({"id": True, "first_name": "Name", "is_bot": False}, {"id": 71}),
                 "date": (0, True, 1.0, -1),
                 "old_chat_member": ({}, member("unknown"), member("member", True)),
                 "new_chat_member": (member("member", 74), member("member", 0), member("other"))}
        for field, values in cases.items():
            for value in values:
                raw = {"update_id": 1, "chat_member": transition(**{field: value})}
                self.assertIsNone(self.app.parse_update(raw).telegram_chat_member_change())
        for lane in ("poll", "message", "future"):
            body = {"message_id": 7, "chat": {"id": 42}} if lane == "message" else {}
            raw = {"update_id": 1, "chat_member": transition(), lane: body}
            self.assertIsNone(self.app.parse_update(raw).telegram_chat_member_change())
