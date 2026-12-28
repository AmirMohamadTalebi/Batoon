"""Platform-specific command menu diff agrees with existing native entry rules."""
import json
import unittest

import httpx
import batoon as bt


class CommandMenuPlatformDiffTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []

        def respond(request):
            self.calls.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": True})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("1:synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    async def test_native_telegram_one_character_menu_diff_and_publisher(self):
        app = bt.App(self.telegram)

        @app.command("x", description="راهنما")
        async def handler(_):
            self.fail("menu preview must not invoke handlers")

        menu = [bt.BotCommand("x", "راهنما")]
        self.assertEqual(app.command_menu(), menu)
        report = app.command_menu_diff([])
        self.assertEqual(report.added, ("x",))
        self.assertFalse(app.command_menu_diff(menu).has_changes)
        self.assertEqual(self.calls, [])
        self.assertTrue(await app.publish_command_menu())
        self.assertEqual(self.calls, [("setMyCommands", {"commands": [{"command": "x", "description": "راهنما"}]})])

    async def test_telegram_and_bale_native_entry_acceptance_parity(self):
        for bot in (self.telegram, self.bale):
            app = bt.App(bot)
            telegram = bot is self.telegram
            for name, description, accepted_on_telegram, accepted_on_bale in (
                ("x", "guide", True, False), ("_", "guide", True, False),
                ("1", "guide", True, False), ("start", "فارسی", True, True),
                ("START", "guide", False, True), ("x"*32, "guide", True, True),
                ("x"*33, "guide", False, False), ("نام", "guide", False, False),
                ("bad/name", "guide", False, False), ("ok", " ", False, False),
                ("ok", "x"*256, True, True), ("ok", "x"*257, False, False),
                ("ok", "private\ud800", False, False), ("", "guide", False, False),
            ):
                count = len(self.calls)
                menu = [bt.BotCommand(name, description)]
                accepted = accepted_on_telegram if telegram else accepted_on_bale
                with self.subTest(telegram=telegram, case=count, accepted=accepted):
                    if accepted:
                        self.assertEqual(app.command_menu_diff(menu).removed, (name,))
                        self.assertEqual(len(self.calls), count)
                        self.assertTrue(await bot.set_my_commands(menu))
                        self.assertEqual(len(self.calls), count + 1)
                    else:
                        with self.assertRaises(ValueError) as diff:
                            app.command_menu_diff(menu)
                        with self.assertRaises(ValueError) as publish:
                            await bot.set_my_commands(menu)
                        self.assertEqual(str(diff.exception), str(publish.exception))
                        self.assertNotIn("private", str(diff.exception))
                        self.assertEqual(len(self.calls), count)

    async def test_telegram_count_limit_both_current_and_desired(self):
        app = bt.App(self.telegram)
        hundred = [bt.BotCommand(f"c{i}", "guide") for i in range(100)]
        self.assertEqual(len(app.command_menu_diff(hundred).removed), 100)
        self.assertEqual(self.calls, [])
        self.assertTrue(await self.telegram.set_my_commands(hundred))
        self.assertEqual(len(self.calls), 1)
        over = hundred + [bt.BotCommand("extra", "guide")]
        with self.assertRaises(ValueError):
            app.command_menu_diff(over)
        with self.assertRaises(ValueError):
            await self.telegram.set_my_commands(over)
        for item in over:
            @app.command(item.command, description=item.description)
            async def handler(_):
                self.fail("must not invoke handlers")
        self.assertEqual(len(app.command_menu()), 101)
        with self.assertRaises(ValueError):
            app.command_menu_diff([])
        with self.assertRaises(ValueError):
            await app.publish_command_menu()
        self.assertEqual(len(self.calls), 1)

    async def test_empty_and_duplicate_detached_policy(self):
        for bot in (self.telegram, self.bale):
            app = bt.App(bot)
            count = len(self.calls)
            self.assertFalse(app.command_menu_diff([]).has_changes)
            self.assertFalse(await app.publish_command_menu())
            with self.assertRaises(ValueError):
                app.command_menu_diff([bt.BotCommand("ok", "first"), bt.BotCommand("ok", "second")])
            self.assertEqual(len(self.calls), count)
        bale_app = bt.App(self.bale)
        large = [bt.BotCommand(f"c{i}", "guide") for i in range(256)]
        self.assertEqual(len(bale_app.command_menu_diff(large).removed), 256)
        with self.assertRaises(ValueError):
            bale_app.command_menu_diff(large + [bt.BotCommand("extra", "guide")])
        self.assertEqual(self.calls, [])

    def test_platform_read_uses_native_storage_without_adapter_override(self):
        class CustomBot(bt.Bot):
            @property
            def _platform(self):
                raise AssertionError("stored platform should be read directly")

            @_platform.setter
            def _platform(self, value):
                self.__dict__["_platform"] = value

        custom = CustomBot("1:synthetic", platform="telegram", http_client=self.http)
        app = bt.App(custom)
        self.assertEqual(app.command_menu_diff([bt.BotCommand("x", "guide")]).removed, ("x",))
        self.assertEqual(self.calls, [])
