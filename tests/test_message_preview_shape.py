"""Deferred, offline-only message preview shape regression."""
import unittest
from unittest.mock import AsyncMock, Mock

import batoon as bt
from batoon.filters import MessageFilter


class MessagePreviewShapeTests(unittest.TestCase):
    def test_bad_shape_is_rejected_before_predicates_or_handlers(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        command_predicate = Mock(return_value=True)
        ordinary_predicate = Mock(return_value=True)
        command, ordinary, edited = AsyncMock(), AsyncMock(), AsyncMock()
        app.command("help", filter=MessageFilter(command_predicate))(command)
        app.on_message(MessageFilter(ordinary_predicate))(ordinary)
        app.on_edited_message(MessageFilter(ordinary_predicate))(edited)
        invalid = (
            bt.Message(False, bt.Chat(7), "/help", {}, bot),
            bt.Message(9, bt.Chat(7), {"PRIVATE-MARKER": 1}, {}, bot),
            bt.Message(9, bt.Chat(False), "/help", {}, bot),
            bt.Message(9, bt.Chat(7), "/help", ["PRIVATE-MARKER"], bot),
        )
        for message in invalid:
            for provider in (app, app.router):
                for preview in (provider.command_route_for, provider.message_route_for,
                                lambda value: provider.message_route_for(value, edited=True)):
                    with self.assertRaisesRegex(ValueError, "Cannot preview") as error:
                        preview(message)
                    self.assertNotIn("PRIVATE-MARKER", str(error.exception))
        command_predicate.assert_not_called()
        ordinary_predicate.assert_not_called()
        for handler in (command, ordinary, edited):
            handler.assert_not_awaited()
        self.assertFalse(bot.mock_calls)
