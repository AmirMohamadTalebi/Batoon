"""Deferred offline regressions for command-key validation and shared parsing."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class CommandKeyPreflightTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, text):
        return bt.Message(7, bt.Chat(5, "group"), text, {}, self.bot)

    async def test_unreachable_late_alias_leaves_existing_handlers_and_menu_unmodified(self):
        app = bt.App(self.bot)
        old, replacement = AsyncMock(), AsyncMock()
        app.command("guide", aliases="support", description="راهنما")(old)
        manifest, menu = app.describe_routes(), app.command_menu()
        marker = "SYNTHETIC_PRIVATE_KEY"
        invalid = (marker + " suffix", marker + "\tvalue", marker + "@bot",
                   marker + "\u00a0suffix", marker + "\ud800")
        for value in invalid:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "Command name") as raised:
                app.command(value)(replacement)
            self.assertNotIn(marker, str(raised.exception))
            aliases = iter(("support", "incoming", value))
            with self.assertRaisesRegex(ValueError, "Each command alias") as raised:
                app.command("guide", aliases=aliases, description="تغییر")(replacement)
            self.assertNotIn(marker, str(raised.exception))
        self.assertEqual(app.describe_routes(), manifest)
        self.assertEqual(app.command_menu(), menu)
        self.assertIsNone(app.command_route_for(self.message("/incoming")))
        await app.dispatch(bt.Update(1, self.message("/support"), {}))
        old.assert_awaited_once()
        replacement.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_valid_local_unicode_punctuation_and_slashes_keep_their_legacy_routes(self):
        app = bt.App(self.bot)
        handler = AsyncMock()
        app.command("Straße", aliases=("خبر!", "راهنما", "docs/guide"))(handler)
        cases = (("/STRASSE@MYBOT", "strasse"), ("/خبر!", "خبر!"),
                 ("/راهنما", "راهنما"), ("/docs/guide", "docs/guide"))
        for idx, (text, name) in enumerate(cases, 1):
            message = self.message(text)
            route = app.command_route_for(message, username="mybot")
            self.assertEqual(route.name, name)
            self.assertEqual(route.alias_of, None if name == "strasse" else "strasse")
            await app.dispatch(bt.Update(idx, message, {}), username="mybot")
        self.assertEqual(handler.await_count, len(cases))
        self.assertTrue(bt.filters.is_command.matches(self.message("/خبر!")))
        self.assertFalse(bt.filters.is_command.matches(self.message("/docs/guide")))
        self.assertEqual(app.command_menu(), [])
        self.assertEqual(self.bot.mock_calls, [])

    async def test_invalid_command_handler_cannot_replace_an_existing_registration(self):
        router = bt.Router()
        handler = AsyncMock()
        router.command("help", aliases="guide")(handler)
        for invalid in (None, "not a handler", bt.filters.chat_type):
            with self.assertRaises(TypeError):
                router.command("help", aliases=("guide", "new"))(invalid)
        self.assertIsNone(router.command_route_for(self.message("/new")))
        await router.dispatch(self.bot, bt.Update(1, self.message("/guide"), {}))
        handler.assert_awaited_once()

    def test_bad_wire_token_is_not_treated_as_a_command_and_valid_args_still_extract(self):
        router = bt.Router()
        router.command("help")(AsyncMock())
        for text in ("/", "/help@bad:name", "/help@", "/broken\ud800"):
            message = self.message(text)
            self.assertFalse(bt.filters.is_command.matches(message))
            self.assertIsNone(router.command_route_for(message, username="mybot"))
        intended = self.message("/HELP@MyBot   first  second  ")
        self.assertTrue(bt.filters.is_command.matches(intended))
        self.assertEqual(router.command_route_for(intended, username="mybot").name, "help")
        self.assertEqual(intended.command_args, "first  second")
