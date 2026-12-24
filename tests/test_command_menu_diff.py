import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import AsyncMock

import batoon as bt


def command(app, name, description, aliases=()):
    @app.command(name, description=description, aliases=aliases)
    async def handler(message):
        raise AssertionError("local comparison must not invoke handlers")


class CommandMenuDiffTests(unittest.IsolatedAsyncioTestCase):
    async def test_names_and_relative_order_detached_no_fetch_publish(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        command(app, "help", "unchanged", aliases=("guide",))
        command(app, "about", "PRIVATE new description")
        command(app, "new", "new description")
        current = [bt.BotCommand("about", "PRIVATE old description"),
                   bt.BotCommand("help", "unchanged"), bt.BotCommand("gone", "gone description")]
        report = app.command_menu_diff(current)
        self.assertIsInstance(report, bt.CommandMenuDiff)
        self.assertEqual(report.added, ("new",))
        self.assertEqual(report.removed, ("gone",))
        self.assertEqual(report.changed, ("about",))
        self.assertEqual(report.current_order, ("about", "help", "gone"))
        self.assertEqual(report.desired_order, ("help", "about", "new"))
        self.assertTrue(report.order_changed)
        self.assertTrue(report.has_changes)
        self.assertNotIn("PRIVATE", repr(report))
        current.clear()
        command(app, "other", "later")
        self.assertEqual(report.desired_order, ("help", "about", "new"))
        self.assertEqual(report.current_order, ("about", "help", "gone"))
        with self.assertRaises(FrozenInstanceError):
            report.added = ()
        with self.assertRaises(TypeError):
            report.__init__()
        self.assertFalse(bot.mock_calls)

    async def test_equal_empty_add_remove_and_description_only(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        self.assertFalse(app.command_menu_diff([]).has_changes)
        report = app.command_menu_diff([bt.BotCommand("old", "previous")])
        self.assertEqual(report.removed, ("old",))
        self.assertFalse(report.order_changed)
        self.assertTrue(report.has_changes)
        self.assertIs(await app.publish_command_menu(), False)
        command(app, "help", "guide")
        command(app, "about", "about")
        self.assertFalse(app.command_menu_diff(app.command_menu()).has_changes)
        report = app.command_menu_diff([bt.BotCommand("help", "old guide"), bt.BotCommand("gone", "old")])
        self.assertEqual((report.added, report.removed, report.changed), (("about",), ("gone",), ("help",)))
        self.assertFalse(report.order_changed)
        self.assertTrue(report.has_changes)
        self.assertFalse(bot.mock_calls)

    async def test_exact_native_snapshot_native_publish_bounds_and_duplicates(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)

        class CustomList(list):
            pass

        class CustomCommand(bt.BotCommand):
            pass

        class CustomText(str):
            pass

        for current in (None, (), CustomList(), [{"command": "ok", "description": "ok"}],
                        [CustomCommand("ok", "ok")], [bt.BotCommand(CustomText("ok"), "ok")]):
            with self.assertRaises(TypeError):
                app.command_menu_diff(current)
        for current in ([object.__new__(bt.BotCommand)], [bt.BotCommand("x", "ok")],
                        [bt.BotCommand("bad/name", "ok")], [bt.BotCommand("نام", "ok")],
                        [bt.BotCommand("ok", " ")], [bt.BotCommand("ok", "x"*257)],
                        [bt.BotCommand("ok", "PRIVATE\ud800")], [bt.BotCommand("ok", "a"), bt.BotCommand("ok", "b")],
                        [bt.BotCommand(f"c{i}", "ok") for i in range(257)]):
            with self.assertRaises(ValueError) as caught:
                app.command_menu_diff(current)
            self.assertNotIn("PRIVATE", str(caught.exception))
        report = app.command_menu_diff([bt.BotCommand("OK", "x"*256), bt.BotCommand("ok", "x")])
        self.assertEqual(report.removed, ("OK", "ok"))
        command(app, "help", "x"*257)
        with self.assertRaises(ValueError):
            app.command_menu_diff([])
        self.assertEqual(app.command_menu(), [bt.BotCommand("help", "x"*257)])
        self.assertFalse(bot.mock_calls)

    async def test_native_scope_does_not_invoke_custom_preview(self):
        bot = AsyncMock(spec=bt.Bot)
        calls = []

        class CustomRouter(bt.Router):
            def command_menu(self):
                calls.append("router")
                return [bt.BotCommand("custom", "old behavior")]

        class CustomApp(bt.App):
            def command_menu(self):
                calls.append("app")
                return [bt.BotCommand("custom", "old behavior")]

        for app in (bt.App(bot, router=CustomRouter()), CustomApp(bot)):
            with self.assertRaises(TypeError):
                app.command_menu_diff([])
            self.assertEqual(app.command_menu(), [bt.BotCommand("custom", "old behavior")])
        self.assertEqual(calls, ["router", "app"])
        self.assertFalse(bot.mock_calls)
