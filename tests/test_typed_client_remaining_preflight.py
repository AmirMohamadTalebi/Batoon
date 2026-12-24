"""Synthetic/deferred checks for early validation of remaining typed Bot helpers."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx

import batoon as bt


class TypedRemainingPreflightTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []

        def respond(request):
            operation = request.url.path.rsplit("/", 1)[-1]
            params = json.loads(request.content)
            self.calls.append((operation, params))
            if operation == "sendMessage":
                return httpx.Response(200, json={"ok": True, "result": {
                    "message_id": 8, "chat": {"id": 4}, "text": params.get("text"),
                }})
            if operation == "createForumTopic":
                return httpx.Response(200, json={"ok": True, "result": {
                    "message_thread_id": 12, "name": params["name"],
                }})
            return httpx.Response(200, json={"ok": True, "result": True})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic-remaining-token", http_client=self.http)

    def test_invalid_from_env_argument_gives_safe_hint_before_lookup(self):
        for value in (None, 42, ["synthetic-private-value"], " \t", "VAR=synthetic-private-value"):
            with self.subTest(value_type=type(value)), patch("batoon.client.os.environ.get") as read:
                with self.assertRaisesRegex(ValueError, "environment variable name") as raised:
                    bt.Bot.from_env(value, http_client=self.http)
                read.assert_not_called()
            self.assertNotIn("synthetic-private-value", str(raised.exception))

    async def test_invalid_typed_destinations_actions_and_text_do_not_send(self):
        cases = (
            (self.bot.send_chat_action, (False, "typing"), TypeError),
            (self.bot.send_chat_action, (4, True), TypeError),
            (self.bot.send_chat_action, (4, "Typing"), ValueError),
            (self.bot.send_text, (4, 8), TypeError),
            (self.bot.send_text, (4, " \t"), ValueError),
            (self.bot.send_text, (4, "\ud800"), ValueError),
            (self.bot.send_text, (True, "سلام"), TypeError),
            (self.bot.ask_review, (0, 0), ValueError),
            (self.bot.ask_review, (-12, 0), ValueError),
            (self.bot.create_forum_topic, ("@group", "پشتیبانی"), ValueError),
            (self.bot.edit_forum_topic, ("@group", 12, ""), ValueError),
            (self.bot.delete_forum_topic, (True, 12), TypeError),
        )
        for method, args, kind in cases:
            with self.subTest(method=method.__name__, kind=kind), self.assertRaises(kind):
                await method(*args)
        self.assertEqual(self.calls, [])

    async def test_valid_forms_and_raw_extension_are_preserved(self):
        self.assertIs(await self.bot.send_chat_action("@example", "typing"), True)
        self.assertEqual((await self.bot.send_text(4, "  سلام\n!")).text, "  سلام\n!")
        self.assertIs(await self.bot.ask_review(4, 0), True)
        self.assertEqual((await self.bot.create_forum_topic("4", "پشتیبانی")).message_thread_id, 12)
        # The typed action enum does not constrain callers of the raw API.
        self.assertIs(await self.bot.call("sendChatAction", chat_id=4, action="futureAction"), True)
        self.assertEqual(self.calls, [
            ("sendChatAction", {"chat_id": "@example", "action": "typing"}),
            ("sendMessage", {"chat_id": 4, "text": "  سلام\n!"}),
            ("askReview", {"user_id": 4, "delay_seconds": 0}),
            ("createForumTopic", {"chat_id": "4", "name": "پشتیبانی"}),
            ("sendChatAction", {"chat_id": 4, "action": "futureAction"}),
        ])

    async def test_sticker_packs_reject_invalid_json_without_echoing_private_values(self):
        cyclic = {}
        cyclic["synthetic-private-marker"] = cyclic
        stickers = (
            ({"synthetic-private-marker": float("nan")}, ValueError),
            ({"synthetic-private-marker": object()}, ValueError),
            ({"synthetic-private-marker": "\ud800"}, ValueError),
            ({"synthetic-private-marker": {1: "value"}}, TypeError),
            (cyclic, ValueError),
        )
        for raw, kind in stickers:
            with self.subTest(kind=kind), self.assertRaises(kind) as raised:
                await self.bot.add_sticker_to_set(4, "Existing_1", raw)
            self.assertNotIn("synthetic-private-marker", str(raised.exception))
            self.assertIsNone(raised.exception.__context__)
        with self.assertRaisesRegex(ValueError, "user_id"):
            await self.bot.create_new_sticker_set(-4, "Valid", "نام", [{"opaque": 1}])
        with self.assertRaisesRegex(ValueError, "name"):
            await self.bot.add_sticker_to_set(4, "invalid pack/name", {"opaque": 1})
        self.assertEqual(self.calls, [])
        raw = {"unknown_bale_field": {"keep": ["آ", False, None, {"values": [2, "three"]}]}}
        self.assertIs(await self.bot.add_sticker_to_set(4, "Existing_1", raw), True)
        self.assertEqual(self.calls, [("addStickerToSet", {"user_id": 4, "name": "Existing_1", "sticker": raw})])

    async def test_upload_rejects_directory_before_opening_and_keeps_missing_file_error(self):
        with tempfile.TemporaryDirectory() as directory:
            invalid = Path(directory) / "not-a-file.webp"
            invalid.mkdir()
            missing = Path(directory) / "missing.webp"
            with patch("batoon.client._open_upload_stream", side_effect=AssertionError("no file should be opened")):
                with self.assertRaises(IsADirectoryError):
                    await self.bot.upload_sticker_file(4, invalid)
                with self.assertRaises(IsADirectoryError):
                    await self.bot.send_photo(4, invalid)
                with self.assertRaises(FileNotFoundError):
                    await self.bot.set_my_profile_photo(missing)
        self.assertEqual(self.calls, [])
