"""Deferred offline regression coverage for explicitly publishing a local command menu."""
import json
import unittest
from unittest.mock import AsyncMock, Mock

import httpx

import batoon as bt


class CommandMenuPublicationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.status = 200
        self.result = True

        def fake(request):
            method = request.url.path.rsplit("/", 1)[-1]
            self.requests.append((method, json.loads(request.content)))
            if self.status == 200:
                return httpx.Response(200, json={"ok": True, "result": self.result})
            return httpx.Response(self.status, json={"ok": False})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.app = bt.App(bt.Bot("TEST", http_client=http))

    async def test_publishes_only_current_described_primary_commands_once(self):
        child = bt.Router()
        handler = AsyncMock()
        check = Mock(side_effect=AssertionError("publishing is not dispatch"))
        self.app.command("Guide", aliases=("Intro",), description="راهنما")(handler)
        child.command("Settings", description="تنظیمات",
                      filter=bt.filters.MessageFilter(check))(handler)
        child.command("private")(handler)
        self.app.include_router(child)
        child.command("later", description="بعداً")(handler)
        self.app.command("Superseded", description="حذف از منو")(handler)
        self.app.command("Superseded")(handler)
        menu = self.app.command_menu()
        self.assertEqual(self.requests, [])
        self.assertIs(await self.app.publish_command_menu(), True)
        self.assertEqual(self.requests, [("setMyCommands", {"commands": [
            {"command": "guide", "description": "راهنما"},
            {"command": "settings", "description": "تنظیمات"},
        ]})])
        self.assertEqual(self.app.command_menu(), menu)
        check.assert_not_called()
        handler.assert_not_called()

    async def test_empty_menu_is_a_no_op_unless_explicitly_cleared(self):
        self.app.command("internal")(AsyncMock())
        self.assertIs(await self.app.publish_command_menu(), False)
        self.assertIs(await self.app.publish_command_menu(clear_if_empty=False), False)
        for invalid in ("yes", 1, None):
            with self.assertRaisesRegex(TypeError, "must be a boolean"):
                await self.app.publish_command_menu(clear_if_empty=invalid)
        self.assertEqual(self.requests, [])
        self.assertIs(await self.app.publish_command_menu(clear_if_empty=True), True)
        self.assertEqual(self.requests, [("deleteMyCommands", {})])
        self.assertEqual(self.app.describe_routes().commands[0].name, "internal")

    async def test_clear_if_empty_does_not_clear_a_nonempty_menu_and_false_is_preserved(self):
        self.app.command("help", description="راهنما")(AsyncMock())
        self.result = False
        self.assertIs(await self.app.publish_command_menu(clear_if_empty=True), False)
        self.assertEqual(self.requests, [
            ("setMyCommands", {"commands": [{"command": "help", "description": "راهنما"}]}),
        ])

    async def test_client_menu_validation_stops_before_writing_a_bad_snapshot(self):
        handler = AsyncMock()
        self.app.command("support", description="پشتیبانی")(handler)
        self.app.command("u", description="مسیری معتبر اما نام منوی نامعتبر")(handler)
        self.assertEqual(len(self.app.command_menu()), 2)
        with self.assertRaisesRegex(ValueError, "2–32"):
            await self.app.publish_command_menu()
        self.assertEqual(self.requests, [])
        handler.assert_not_called()

    async def test_server_errors_are_not_retried_and_success_shape_still_validated(self):
        self.app.command("help", description="راهنما")(AsyncMock())
        for status, value, error in ((200, 1, bt.ResponseError), (503, None, bt.APIError)):
            self.status, self.result = status, value
            with self.assertRaises(error):
                await self.app.publish_command_menu()
        self.assertEqual([method for method, _ in self.requests], ["setMyCommands", "setMyCommands"])

    async def test_custom_bot_menu_result_requires_boolean_without_retry(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        self.assertIs(await app.publish_command_menu(), False)
        bot.delete_my_commands.assert_not_awaited()
        bot.delete_my_commands.return_value = {"synthetic-private": True}
        with self.assertRaisesRegex(bt.ResponseError, "boolean result") as cleared:
            await app.publish_command_menu(clear_if_empty=True)
        self.assertNotIn("synthetic-private", str(cleared.exception))
        bot.delete_my_commands.assert_awaited_once()

        app.command("help", description="راهنما")(AsyncMock())
        menu = app.command_menu()
        bot.set_my_commands.return_value = 1
        with self.assertRaisesRegex(bt.ResponseError, "boolean result"):
            await app.publish_command_menu()
        bot.set_my_commands.assert_awaited_once_with(menu)
        bot.set_my_commands.return_value = False
        self.assertIs(await app.publish_command_menu(), False)
        self.assertEqual(bot.set_my_commands.await_count, 2)
        self.assertEqual(app.command_menu(), menu)
        self.assertEqual(self.requests, [])

    async def test_polling_start_does_not_publish_described_menu(self):
        requests = []

        def fake(request):
            method = request.url.path.rsplit("/", 1)[-1]
            requests.append(method)
            if method == "getWebhookInfo":
                return httpx.Response(200, json={"ok": True, "result": {"url": ""}})
            if method == "getMe":
                return httpx.Response(200, json={"ok": True, "result": {}})
            if method == "getUpdates":
                return httpx.Response(429, json={"ok": False})
            self.fail(f"Unrequested polling-start API call: {method}")

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake), trust_env=False) as http:
            app = bt.App(bt.Bot("TEST", http_client=http))
            app.command("help", description="راهنما")(AsyncMock())
            with self.assertRaises(bt.APIError):
                await app.start()
        self.assertEqual(requests, ["getWebhookInfo", "getMe", "getUpdates"])
