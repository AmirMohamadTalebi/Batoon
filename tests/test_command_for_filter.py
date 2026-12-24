import unittest
from unittest.mock import AsyncMock

import batoon as bt


class CommandForFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, text, **raw):
        return bt.Message(9, bt.Chat(42, "group"), text, raw, self.bot)

    async def test_addressed_unaddressed_bounded_and_no_caption_fallback(self):
        default = bt.filters.command_for("MyBot")
        specific = bt.filters.command_for("MyBot", include_unaddressed=False)
        for text in ("/help@MYBOT", "/legacy/path@mybot"):
            self.assertTrue(default.matches(self.message(text)))
            self.assertTrue(specific.matches(self.message(text)))
        self.assertFalse(bt.filters.is_command.matches(self.message("/legacy/path@mybot")))
        for text in ("/other@AnotherBot", "/help@", "/help@a@b", " /help@MyBot",
                     "/help@MyBot PRIVATE\ud800", "/x " + "x"*4094, None, True):
            self.assertFalse(default.matches(self.message(text)))
            self.assertFalse(specific.matches(self.message(text)))
        self.assertTrue(default.matches(self.message('/help "unclosed')))
        self.assertFalse(specific.matches(self.message('/help "unclosed')))
        self.assertTrue(default.matches(self.message("/x " + "😀"*4093)))
        self.assertTrue(bt.filters.command_for("STRASSE").matches(self.message("/help@Straße")))
        self.assertFalse(default.matches(self.message(None, caption="/help@MyBot")))
        self.assertFalse(self.bot.mock_calls)

    async def test_existing_routing_priority_and_edited_messages(self):
        app = bt.App(self.bot)
        calls = []

        @app.command("help")
        async def known(message):
            calls.append("known")

        @app.on_message(bt.filters.command_for("MyBot"))
        async def local(message):
            calls.append("local")

        @app.on_message()
        async def fallback(message):
            calls.append("fallback")

        @app.on_edited_message(bt.filters.command_for("MyBot", include_unaddressed=False))
        async def edited(message):
            calls.append("edited")

        for index, (kind, text) in enumerate((
            ("message", "/help@MYBOT"), ("message", "/unknown@MyBot"),
            ("message", "/unknown"), ("message", "/help@OtherBot"),
            ("edited_message", "/unknown@MyBot"), ("edited_message", "/unknown@OtherBot"),
        )):
            payload = {"update_id": index, kind: {"message_id": 9, "chat": {"id": 42}, "text": text}}
            await app.dispatch(payload, username="MyBot")
        self.assertEqual(calls, ["known", "local", "local", "fallback", "edited"])
        self.assertFalse(self.bot.mock_calls)

    async def test_config_preflight_and_uncalled_factory_registration(self):
        class CustomText(str):
            pass
        for invalid in (None, True, 1, CustomText("MyBot")):
            with self.assertRaises(TypeError):
                bt.filters.command_for(invalid)
        for invalid in ("", "@", "My Bot", "PRIVATE/path", "a:b", "a\\b", "a\ud800", "x"*129):
            with self.assertRaises(ValueError) as caught:
                bt.filters.command_for(invalid)
            self.assertNotIn("PRIVATE", str(caught.exception))
        with self.assertRaises(TypeError):
            bt.filters.command_for("MyBot", include_unaddressed=1)
        self.assertTrue(bt.filters.command_for("a"*128).matches(self.message("/help@" + "A"*128)))
        app = bt.App(self.bot)
        for register in (app.on_message, app.on_callback):
            with self.assertRaises(TypeError):
                register(bt.filters.command_for)

    async def test_preserves_legacy_subclass_command_override(self):
        class CustomMessage(bt.Message):
            def _command_parts(self):
                return ("help@MyBot", "custom")

        message = CustomMessage(9, bt.Chat(42, "group"), "ordinary text", {}, self.bot)
        self.assertTrue(bt.filters.is_command.matches(message))
        self.assertEqual(message.command_args, "custom")
        self.assertFalse(bt.filters.command_for("MyBot").matches(message))
