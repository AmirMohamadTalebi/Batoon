"""Synthetic transport coverage for typed bot profiles and command menus."""
import json
from types import MappingProxyType
import unittest

import httpx

import batoon as bt


class TypedProfileAndMenuTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.result = True
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic-profile-test-token", http_client=self.http)

    def respond(self, request):
        self.requests.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
        return httpx.Response(200, json={"ok": True, "result": self.result})

    async def test_typed_profile_and_original_raw_method_keep_extra_fields(self):
        self.result = {"id": 71, "is_bot": True, "first_name": "پشتیبان", "username": "support",
                       "can_join_groups": False, "future_bale_field": {"available": True}}
        profile = await self.bot.get_me_user()
        self.assertIsInstance(profile, bt.User)
        self.assertEqual((profile.id, profile.first_name, profile.username), (71, "پشتیبان", "support"))
        self.assertIs(profile.is_bot, True)
        self.assertIs(profile.can_join_groups, False)
        self.assertIsNone(profile.language_code)
        self.assertEqual(profile.raw, self.result)
        self.assertEqual(await self.bot.get_me(), self.result)
        self.assertEqual(self.requests, [("getMe", {}), ("getMe", {})])

    async def test_typed_validation_does_not_change_raw_profile_behavior(self):
        valid = {"id": 9, "is_bot": True, "first_name": "پشتیبان"}
        for profile in ({}, {"id": 9, "first_name": "پشتیبان"}, {"id": 9, "is_bot": True},
                        {**valid, "id": True}, {**valid, "id": -1}, {**valid, "id": "42"}, {**valid, "id": 0},
                        {**valid, "is_bot": 1}, {**valid, "is_bot": None}, {**valid, "first_name": 1},
                        {**valid, "username": ["sensitive-fixture"]},
                        {**valid, "can_join_groups": "sensitive-fixture"}):
            with self.subTest(profile=profile):
                self.result = profile
                with self.assertRaises(bt.ResponseError) as raised:
                    await self.bot.get_me_user()
                self.assertNotIn("sensitive-fixture", str(raised.exception))
                self.assertEqual(await self.bot.get_me(), profile)
        self.result = {**valid, "username": None}
        self.assertIsNone((await self.bot.get_me_user()).username)

    async def test_mixed_menu_entries_are_copied_and_empty_is_explicit(self):
        entry = {"command": "support", "description": "پاسخ به سؤال‌ها"}
        menu = (bt.BotCommand("start", "سلام"), MappingProxyType(entry))
        self.assertIs(await self.bot.set_my_commands(menu), True)
        self.assertEqual(entry, {"command": "support", "description": "پاسخ به سؤال‌ها"})
        self.result = False
        self.assertIs(await self.bot.set_my_commands([]), False)
        self.assertEqual(self.requests, [
            ("setMyCommands", {"commands": [{"command": "start", "description": "سلام"}, entry]}),
            ("setMyCommands", {"commands": []}),
        ])

    async def test_invalid_menu_rejects_entire_batch_before_request(self):
        valid = bt.BotCommand("help", "راهنما")
        values = (
            ("", TypeError), (b"", TypeError), (memoryview(b""), TypeError), (iter(()), TypeError),
            ({"command": "help"}, TypeError),
            ([valid, {"command": "start", "description": "سلام", "extra": "sensitive-fixture"}], ValueError),
            ([valid, {"command": "start"}], ValueError), ([valid, object()], TypeError),
            ([bt.BotCommand("start", 1)], TypeError), ([bt.BotCommand("/start", "سلام")], ValueError),
            ([bt.BotCommand("start@bot", "سلام")], ValueError), ([bt.BotCommand("star t", "سلام")], ValueError),
            ([bt.BotCommand("x", "سلام")], ValueError), ([bt.BotCommand("x" * 33, "سلام")], ValueError),
            ([bt.BotCommand("بله", "سلام")], ValueError), ([bt.BotCommand("xx", "ش" * 257)], ValueError),
            ([bt.BotCommand("start", "  ")], ValueError), ([bt.BotCommand("start", "\ud800")], ValueError),
        )
        for commands, error in values:
            with self.subTest(error=error.__name__), self.assertRaises(error) as raised:
                await self.bot.set_my_commands(commands)
            self.assertNotIn("sensitive-fixture", str(raised.exception))
        self.assertEqual(self.requests, [])

    async def test_bale_command_length_boundaries_and_description_characters(self):
        entries = [bt.BotCommand("A1", "ش"), bt.BotCommand("_" + "Z" * 31, "ش" * 256)]
        self.assertIs(await self.bot.set_my_commands(entries), True)
        self.assertEqual(self.requests[-1][1]["commands"], [
            {"command": entry.command, "description": entry.description} for entry in entries
        ])

    async def test_menu_requires_boolean_response_and_does_not_change_raw_call(self):
        self.result = 1
        with self.assertRaises(bt.ResponseError):
            await self.bot.set_my_commands(())
        self.assertEqual(await self.bot.call("setMyCommands", commands=[{"vendor": True}]), 1)
        self.assertEqual(self.requests[-1], ("setMyCommands", {"commands": [{"vendor": True}]}))

    async def test_contact_and_location_require_exact_reply_message_id_types(self):
        for reply_id in (True, "4", 4.0):
            with self.subTest(reply_id=reply_id):
                with self.assertRaisesRegex(TypeError, "reply_to_message_id"):
                    await self.bot.send_contact(1, "01234", "Name", reply_to_message_id=reply_id)
                with self.assertRaisesRegex(TypeError, "reply_to_message_id"):
                    await self.bot.send_location(1, 21, 22, reply_to_message_id=reply_id)
        self.assertEqual(self.requests, [])
        self.result = {"message_id": 9, "chat": {"id": 1, "type": "private"}}
        await self.bot.send_contact(1, "01234", "Name", reply_to_message_id=4)
        await self.bot.send_location(1, 21, 22)
        self.assertEqual(self.requests[0][1]["reply_to_message_id"], 4)
        self.assertNotIn("reply_to_message_id", self.requests[1][1])
