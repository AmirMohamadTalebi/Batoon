"""Deferred offline regressions for command syntax parity and safe diagnostic repr."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class RouteDiagnosticConsistencyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, text):
        return bt.Message(7, bt.Chat(5, "private"), text, {}, self.bot)

    async def test_invalid_mention_syntax_can_reach_an_ordinary_text_handler(self):
        app = bt.App(self.bot)
        command, ordinary = AsyncMock(), AsyncMock()
        app.command("help")(command)
        app.on_message(bt.filters.text & ~bt.filters.is_command)(ordinary)
        for index, target in enumerate(("bot:name", "bot\\name", "bot\u200f", "bot/name", "bot@name"), 1):
            message = self.message(f"/help@{target}")
            self.assertIsNone(app.command_route_for(message, username=target))
            self.assertFalse(bt.filters.is_command.matches(message))
            route = app.message_route_for(message, username=target)
            self.assertEqual((route.kind, route.filter_position), ("filtered", 1))
            await app.dispatch(bt.Update(index, message, {}), username=target)
        self.assertEqual(ordinary.await_count, 5)
        command.assert_not_called()
        self.assertTrue(bt.filters.is_command.matches(self.message("/help@OtherBot")))
        self.assertIsNone(app.command_route_for(self.message("/help@OtherBot"), username="MyBot"))
        self.assertEqual(self.bot.mock_calls, [])

    def test_preview_keeps_command_metadata_explicit_but_absent_from_repr(self):
        app = bt.App(self.bot)
        handler = AsyncMock()
        app.command("synthetic-private-command", aliases="synthetic-private-alias")(handler)
        message = self.message("/synthetic-private-alias confidential-argument")
        route = app.message_route_for(message)
        self.assertEqual(route.command, bt.CommandRoute(
            "synthetic-private-alias", "synthetic-private-command", False,
        ))
        self.assertIn("command", repr(route))
        self.assertNotIn("synthetic-private", repr(route))
        self.assertNotIn("confidential-argument", repr(route))
        handler.assert_not_called()
