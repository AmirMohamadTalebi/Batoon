"""Local test fixtures for opt-in command menus, Python filters, and reply layout."""
import re
import unittest
from unittest.mock import AsyncMock, Mock

import batoon as bt


class CommandMenuTests(unittest.IsolatedAsyncioTestCase):
    async def test_preview_ignores_aliases_and_filters_without_weakening_dispatch(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        condition = Mock(return_value=False)
        handler = AsyncMock()
        app.command("Help", aliases="Guide", description="راهنما",
                    filter=bt.filters.MessageFilter(condition))(handler)
        app.command("private")(handler)
        app.on_message(AsyncMock())
        self.assertEqual(app.command_menu(), [bt.BotCommand("help", "راهنما")])
        app.command_menu().clear()
        self.assertEqual(app.command_menu(), [bt.BotCommand("help", "راهنما")])
        self.assertNotIn("راهنما", repr(app.describe_routes()))
        condition.assert_not_called()
        handler.assert_not_called()
        self.assertEqual(bot.mock_calls, [])
        await app.dispatch({"update_id": 1, "message": {
            "message_id": 2, "chat": {"id": 3, "type": "group"}, "text": "/guide",
        }})
        condition.assert_called_once()
        handler.assert_not_called()

    def test_composition_is_snapshot_and_replacements_clear_stale_descriptions(self):
        root, child = bt.Router(), bt.Router()
        handler = AsyncMock()
        child.command("Help", aliases="guide", description="A")(handler)
        child.command("Where", description="B")(handler)
        root.include_router(child)
        child.command("help")(handler)
        self.assertEqual(root.command_menu(), [bt.BotCommand("help", "A"), bt.BotCommand("where", "B")])
        self.assertEqual(child.command_menu(), [bt.BotCommand("where", "B")])
        root.command("lookup", aliases="where", description="C")(handler)
        root.command("guide", description="D")(handler)
        root.command("HELP")(handler)
        self.assertEqual(root.command_menu(), [bt.BotCommand("guide", "D"), bt.BotCommand("lookup", "C")])
        colliding = bt.Router()
        colliding.command("wanted", description="Not copied")(handler)
        colliding.command("lookup", description="Collision")(handler)
        with self.assertRaises(ValueError):
            root.include_router(colliding)
        self.assertEqual(root.command_menu(), [bt.BotCommand("guide", "D"), bt.BotCommand("lookup", "C")])

    def test_invalid_opt_in_does_not_change_previous_registrations(self):
        router = bt.Router()
        handler = AsyncMock()
        router.command("help", description="A")(handler)
        for description, error in ((False, TypeError), ("  ", ValueError), ("\ud800", ValueError)):
            with self.subTest(error=error), self.assertRaises(error):
                router.command("help", aliases="guide", description=description)(handler)
        with self.assertRaises(ValueError):
            router.command("help", aliases=("guide", None), description="B")(handler)
        with self.assertRaises(ValueError):
            router.command("bad\ud800", description="valid")(handler)
        self.assertEqual(router.command_menu(), [bt.BotCommand("help", "A")])
        self.assertEqual(router.describe_routes().commands, (bt.CommandRoute("help", None, False),))


class DeveloperFilterTests(unittest.TestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.message = bt.Message(1, bt.Chat(2), "وضعیت سفارش ۴۲", {}, self.bot)

    def test_composition_short_circuits_left_to_right_and_validates_eagerly(self):
        yes, no = Mock(return_value=True), Mock(return_value=False)
        self.assertTrue(bt.filters.any_of(bt.filters.MessageFilter(yes),
                                          bt.filters.MessageFilter(no)).matches(self.message))
        yes.assert_called_once_with(self.message)
        no.assert_not_called()
        yes.reset_mock()
        self.assertFalse(bt.filters.all_of(bt.filters.MessageFilter(no),
                                           bt.filters.MessageFilter(yes)).matches(self.message))
        yes.assert_not_called()
        no.assert_called_once_with(self.message)
        self.assertFalse(bt.filters.any_of().matches(self.message))
        with self.assertRaises(ValueError):
            bt.filters.all_of()
        for compose in (bt.filters.all_of, bt.filters.any_of):
            with self.assertRaises(TypeError):
                compose(bt.filters.text, "not a filter")

    def test_regex_compiled_flags_invalid_patterns_and_no_text(self):
        condition = bt.filters.regex(r"سفارش\s+\d+")
        self.assertTrue(condition.matches(self.message))
        self.assertFalse(condition.matches(bt.Message(
            1, bt.Chat(2), None, {"caption": "سفارش ۴۲"}, self.bot,
        )))
        latin = bt.Message(1, bt.Chat(2), "prefix: HELP", {}, self.bot)
        self.assertTrue(bt.filters.Regex(r"help$", flags=re.IGNORECASE).matches(latin))
        self.assertTrue(bt.filters.regex(re.compile(r"help$", re.I)).matches(latin))
        with self.assertRaises(TypeError):
            bt.filters.regex(re.compile(b"bytes"))
        with self.assertRaises(TypeError):
            bt.filters.regex("pattern", flags=True)
        with self.assertRaises(re.error):
            bt.filters.regex("[")


class ReplyLayoutTests(unittest.TestCase):
    def test_rows_preserve_order_and_content_without_mutating_input(self):
        buttons = ["راهنما", bt.KeyboardButton.contact("تماس"), "بازگشت"]
        layout = bt.ReplyKeyboardMarkup.from_buttons(buttons, columns=2)
        buttons.clear()
        self.assertEqual(layout.to_dict(), {
            "keyboard": [["راهنما", {"text": "تماس", "request_contact": True}], ["بازگشت"]],
        })

    def test_flat_input_errors_cannot_produce_a_malformed_keyboard(self):
        for buttons, columns, error in (
            ("whole label", 2, TypeError), ([], 2, ValueError), (["text"], 0, ValueError),
            (["text"], True, TypeError), ([""], 2, ValueError),
            ([bt.InlineButton.disabled("inline")], 2, TypeError),
        ):
            with self.subTest(error=error), self.assertRaises(error):
                bt.ReplyKeyboardMarkup.from_buttons(buttons, columns=columns)
