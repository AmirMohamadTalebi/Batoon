"""Read-only native command-menu comparison on both providers with offline mocks."""
import asyncio
from dataclasses import FrozenInstanceError
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import batoon as bt
from test_offline_network import block_external_network


def entry(name, description):
    return {"command": name, "description": description}


def register(app, name, description, aliases=()):
    handler = AsyncMock()
    app.command(name, description=description, aliases=aliases)(handler)
    return handler


class CommandMenuFetchDiffTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.current = []
        self.status = 200
        self.entered = None
        self.resume = None

        async def serve(request):
            self.calls.append((request.url.host, request.url.path.rsplit("/", 1)[-1],
                               json.loads(request.content)))
            if self.entered is not None:
                self.entered.set()
                await self.resume.wait()
            if self.status != 200:
                return httpx.Response(self.status, json={
                    "ok": False, "description": "synthetic failure", "parameters": {"retry_after": 7},
                })
            content = json.dumps({"ok": True, "result": self.current}, ensure_ascii=True).encode("ascii")
            return httpx.Response(200, content=content, headers={"Content-Type": "application/json"})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)
        self.telegram = bt.Bot("TG_SYNTHETIC", platform="telegram", http_client=self.http)

    async def test_both_native_providers_one_read_unchanged_diff_behavior(self):
        self.current = [entry("about", "old description"), entry("help", "guide"), entry("gone", "old")]
        for bot, host in ((self.bale, "tapi.bale.ai"), (self.telegram, "api.telegram.org")):
            app = bt.App(bot)
            handlers = [register(app, "help", "guide", aliases=("guide",)),
                        register(app, "about", "new description"), register(app, "new", "new")]
            before = len(self.calls)
            report = await app.fetch_command_menu_diff()
            control = app.command_menu_diff([bt.BotCommand(**row) for row in self.current])
            self.assertEqual(report, control)
            self.assertEqual((report.added, report.removed, report.changed), (("new",), ("gone",), ("about",)))
            self.assertTrue(report.order_changed)
            self.assertEqual(self.calls[before:], [(host, "getMyCommands", {})])
            for handler in handlers:
                handler.assert_not_awaited()

    async def test_empty_menus_still_read_once_never_delete_or_publish(self):
        for bot, host in ((self.bale, "tapi.bale.ai"), (self.telegram, "api.telegram.org")):
            empty = bt.App(bot)
            self.current = [entry("help", "old")]
            before = len(self.calls)
            self.assertEqual((await empty.fetch_command_menu_diff()).removed, ("help",))
            self.current = []
            self.assertFalse((await empty.fetch_command_menu_diff()).has_changes)
            register(empty, "help", "guide")
            self.assertEqual((await empty.fetch_command_menu_diff()).added, ("help",))
            self.assertEqual(self.calls[before:], [(host, "getMyCommands", {})] * 3)

    async def test_exact_telegram_scope_and_locale_bale_local_reject(self):
        app = bt.App(self.telegram)
        for scope in ({"type": "default"}, {"type": "all_private_chats"},
                      {"type": "chat", "chat_id": -42},
                      {"type": "chat_member", "chat_id": -42, "user_id": 7}):
            for locale in (None, "", "fa"):
                before = len(self.calls)
                self.assertFalse((await app.fetch_command_menu_diff(scope=scope, language_code=locale)).has_changes)
                expected = {"scope": scope}
                if locale is not None:
                    expected["language_code"] = locale
                self.assertEqual(self.calls[before:], [("api.telegram.org", "getMyCommands", expected)])
        before = len(self.calls)
        for kwargs in ({"language_code": "FA"}, {"language_code": True},
                       {"scope": {"type": "chat_member", "chat_id": 42}},
                       {"scope": {"type": "default", "extra": 1}}):
            with self.assertRaises((TypeError, ValueError)):
                await app.fetch_command_menu_diff(**kwargs)
        bale = bt.App(self.bale)
        for kwargs in ({"language_code": ""}, {"language_code": "fa"}, {"scope": {"type": "default"}}):
            with self.assertRaises(ValueError):
                await bale.fetch_command_menu_diff(**kwargs)
        self.assertEqual(len(self.calls), before)

    async def test_desired_menu_and_scope_are_frozen_before_the_await(self):
        self.entered, self.resume = asyncio.Event(), asyncio.Event()
        app = bt.App(self.telegram)
        register(app, "help", "guide")
        scope = {"type": "chat", "chat_id": -42}
        task = asyncio.create_task(app.fetch_command_menu_diff(scope=scope, language_code="fa"))
        try:
            await asyncio.wait_for(self.entered.wait(), timeout=2)
            register(app, "later", "registered after request started")
            scope["chat_id"] = -99
            self.assertFalse(task.done())
        finally:
            self.resume.set()
        report = await asyncio.wait_for(task, timeout=2)
        self.assertEqual(report.desired_order, ("help",))
        self.assertEqual(tuple(item.command for item in app.command_menu()), ("help", "later"))
        self.assertEqual(self.calls, [("api.telegram.org", "getMyCommands",
                                      {"scope": {"type": "chat", "chat_id": -42}, "language_code": "fa"})])
        with self.assertRaises(FrozenInstanceError):
            report.desired_order = ()

    async def test_invalid_desired_rejected_before_any_read_and_current_errors_no_retry(self):
        # Existing local native menu limits and validation govern the preview.
        for bot in (self.bale, self.telegram):
            app = bt.App(bot)
            register(app, "help", "x" * 257)
            with self.assertRaises(ValueError):
                await app.fetch_command_menu_diff()
        many = bt.App(self.telegram)
        for i in range(101):
            register(many, f"c{i}", "guide")
        with self.assertRaises(ValueError):
            await many.fetch_command_menu_diff()
        self.assertEqual(self.calls, [])
        for bot in (self.bale, self.telegram):
            app = bt.App(bot)
            for invalid in (None, {}, [False], [entry("help", "a"), entry("help", "b")],
                            [entry("help", "SYNTHETIC-PRIVATE\ud800")]):
                self.current = invalid
                before = len(self.calls)
                with self.assertRaises(bt.ResponseError) as caught:
                    await app.fetch_command_menu_diff()
                self.assertNotIn("SYNTHETIC-PRIVATE", str(caught.exception))
                self.assertEqual(len(self.calls), before + 1)
            self.status = 429
            before = len(self.calls)
            with self.assertRaises(bt.APIError) as caught:
                await app.fetch_command_menu_diff()
            self.assertEqual(caught.exception.retry_after, 7)
            self.assertEqual(len(self.calls), before + 1)
            self.status = 200

    async def test_legacy_positional_no_options_adapter_and_native_scope(self):
        class Legacy(bt.Bot):
            def __init__(self):
                self.read_count = 0

            async def get_my_commands(self):
                self.read_count += 1
                return [bt.BotCommand("help", "old")]

        legacy = Legacy()
        app = bt.App(legacy)
        register(app, "help", "new")
        self.assertEqual((await app.fetch_command_menu_diff()).changed, ("help",))
        self.assertEqual(legacy.read_count, 1)
        primary = RuntimeError("synthetic primary")
        with patch.object(self.telegram, "get_my_commands", AsyncMock(side_effect=primary)) as get:
            with self.assertRaises(RuntimeError) as caught:
                await bt.App(self.telegram).fetch_command_menu_diff()
            self.assertIs(caught.exception, primary)
            get.assert_awaited_once_with()
        class CustomRouter(bt.Router):
            def command_menu(self):
                self.fail("not called")
        class CustomApp(bt.App):
            pass
        for custom in (bt.App(self.bale, router=CustomRouter()), CustomApp(self.bale)):
            with self.assertRaises(TypeError):
                await custom.fetch_command_menu_diff()
        self.assertEqual(self.calls, [])
