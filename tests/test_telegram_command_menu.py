"""Deferred provider-specific command-menu contract fixtures."""
import json
import unittest

import httpx

import batoon as bt


class TelegramCommandMenuTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.commands = []

        def transport(request):
            method = request.url.path.rsplit("/", 1)[-1]
            self.calls.append((method, json.loads(request.content), request.url.host))
            result = self.commands if method == "getMyCommands" else True
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    async def test_language_selection_omission_and_explicit_empty(self):
        command = bt.BotCommand("a", "راهنما")
        self.commands = [{"command": "a", "description": "راهنما"}]
        await self.telegram.set_my_commands([command], language_code="fa")
        self.assertEqual(await self.telegram.get_my_commands(language_code="fa"), [command])
        await self.telegram.delete_my_commands(language_code="fa")
        await self.telegram.set_my_commands([], language_code="")
        await self.telegram.delete_my_commands()
        await self.telegram.get_my_commands()
        self.assertEqual(self.calls, [
            ("setMyCommands", {"commands": self.commands, "language_code": "fa"}, "api.telegram.org"),
            ("getMyCommands", {"language_code": "fa"}, "api.telegram.org"),
            ("deleteMyCommands", {"language_code": "fa"}, "api.telegram.org"),
            ("setMyCommands", {"commands": [], "language_code": ""}, "api.telegram.org"),
            ("deleteMyCommands", {}, "api.telegram.org"),
            ("getMyCommands", {}, "api.telegram.org"),
        ])

    async def test_provider_specific_name_bounds_and_no_implicit_case_change(self):
        await self.telegram.set_my_commands([bt.BotCommand("a", "hint")])
        await self.telegram.set_my_commands([bt.BotCommand("z" * 32, "hint")])
        await self.bale.set_my_commands([bt.BotCommand("HELP", "hint")])
        for bad in ("HELP", "a" * 33, "é", "a-b", ""):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                await self.telegram.set_my_commands([bt.BotCommand(bad, "hint")])
        with self.assertRaises(ValueError):
            await self.bale.set_my_commands([bt.BotCommand("a", "hint")])
        self.assertEqual(len(self.calls), 3)

    async def test_telegram_count_capped_and_language_validation_before_io(self):
        await self.telegram.set_my_commands([bt.BotCommand(f"c{i}", "hint") for i in range(100)])
        with self.assertRaisesRegex(ValueError, "at most 100"):
            await self.telegram.set_my_commands([bt.BotCommand(f"c{i}", "hint") for i in range(101)])
        for bad in ("FA", "fa-IR", " ", "éa", "private-value"):
            for method, args in ((self.telegram.set_my_commands, ([],)),
                                 (self.telegram.get_my_commands, ()),
                                 (self.telegram.delete_my_commands, ())):
                with self.subTest(bad=bad, method=method.__name__), self.assertRaises(ValueError) as caught:
                    await method(*args, language_code=bad)
                self.assertNotIn("private-value", str(caught.exception))
        with self.assertRaises(TypeError):
            await self.telegram.get_my_commands(language_code=False)
        for method, args in ((self.bale.set_my_commands, ([],)),
                             (self.bale.get_my_commands, ()),
                             (self.bale.delete_my_commands, ())):
            with self.assertRaisesRegex(ValueError, "only for Telegram"):
                await method(*args, language_code="")
        self.assertEqual(len(self.calls), 1)

    async def test_newer_ephemeral_commands_not_silently_downgraded(self):
        self.commands = [{"command": "a", "description": "hint", "is_ephemeral": False}]
        self.assertEqual(await self.telegram.get_my_commands(), [bt.BotCommand("a", "hint")])
        self.commands[0]["is_ephemeral"] = True
        with self.assertRaisesRegex(bt.ResponseError, "unsupported Telegram command"):
            await self.telegram.get_my_commands()
        self.commands = [{"command": "A", "description": "hint"}]
        with self.assertRaises(bt.ResponseError):
            await self.telegram.get_my_commands()
