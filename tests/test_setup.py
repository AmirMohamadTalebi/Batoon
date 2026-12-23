"""Regression tests for convenient setup and backward-compatible polling."""
import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import batoon as bt


class BotFromEnvTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_variable_and_injected_client(self):
        calls = []

        def fake_bale(request):
            calls.append(request.url.path)
            return httpx.Response(200, json={"ok": True, "result": {"id": 1}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_bale)) as http:
            with patch.dict(os.environ, {"BALE_BOT_TOKEN": "  SYNTHETIC  "}, clear=True):
                async with bt.Bot.from_env(http_client=http) as bot:
                    self.assertEqual(await bot.get_me(), {"id": 1})
                self.assertFalse(http.is_closed)
        self.assertEqual(calls, ["/botSYNTHETIC/getMe"])

    async def test_custom_variable_never_falls_back_to_default(self):
        calls = []

        def fake_bale(request):
            calls.append(request.url.path)
            return httpx.Response(200, json={"ok": True, "result": {}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_bale)) as http:
            with patch.dict(os.environ, {"BALE_BOT_TOKEN": "OTHER", "DEMO_TOKEN": "SYNTHETIC"}, clear=True):
                await bt.Bot.from_env("DEMO_TOKEN", http_client=http).get_me()
            with patch.dict(os.environ, {"BALE_BOT_TOKEN": "OTHER"}, clear=True):
                with self.assertRaisesRegex(ValueError, "selected environment variable") as caught:
                    bt.Bot.from_env("DEMO_TOKEN", http_client=http)
                self.assertNotIn("DEMO_TOKEN", str(caught.exception))
        self.assertEqual(calls, ["/botSYNTHETIC/getMe"])

    async def test_custom_missing_or_blank_never_echoes_name_for_bot_or_app(self):
        key = "synthetic-private-argument"
        for value in (None, "", "  \t\u2003"):
            env = {"BALE_BOT_TOKEN": "unused-synthetic-default"}
            if value is not None:
                env[key] = value
            with patch.dict(os.environ, env, clear=True), patch("batoon.client.httpx.AsyncClient") as client:
                for factory in (bt.Bot.from_env, bt.App.from_env):
                    with self.assertRaisesRegex(ValueError, "Pass its name, not the token") as caught:
                        factory(key)
                    self.assertNotIn(key, str(caught.exception))
                    self.assertNotIn("unused-synthetic-default", str(caught.exception))
                    self.assertIsNone(caught.exception.__context__)
                client.assert_not_called()

    async def test_unencodable_lookup_error_does_not_expose_name_or_create_client(self):
        key = "synthetic-private-argument" + chr(0xD800)
        for factory in (bt.Bot.from_env, bt.App.from_env):
            error = UnicodeEncodeError("utf-8", key, len(key) - 1, len(key), "surrogate")
            with (
                patch("batoon.client.os.environ.get", side_effect=error) as lookup,
                patch("batoon.client.httpx.AsyncClient") as client,
                self.assertRaisesRegex(ValueError, "valid environment variable name") as caught,
            ):
                factory(key)
            lookup.assert_called_once_with(key)
            client.assert_not_called()
            self.assertNotIn("synthetic-private-argument", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)

    async def test_missing_or_blank_token_gives_helpful_error_before_client_creation(self):
        for env in ({}, {"BALE_BOT_TOKEN": ""}, {"BALE_BOT_TOKEN": "  \t"}):
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True):
                with patch("batoon.client.httpx.AsyncClient") as client:
                    with self.assertRaisesRegex(ValueError, "BALE_BOT_TOKEN"):
                        bt.Bot.from_env()
                    client.assert_not_called()

    async def test_invalid_variable_name(self):
        for variable in ("", "A=B", "A\0B"):
            with self.subTest(variable=variable):
                with self.assertRaisesRegex(ValueError, "environment variable name"):
                    bt.Bot.from_env(variable)

    async def test_returns_subclass_and_owns_default_client(self):
        class CustomBot(bt.Bot):
            pass

        env = {"BALE_BOT_TOKEN": "SYNTHETIC"}
        if os.name == "nt":
            env["SystemRoot"] = os.environ["SystemRoot"]  # Required by Windows TLS initialization.
        with patch.dict(os.environ, env, clear=True):
            bot = CustomBot.from_env()
            self.assertIsInstance(bot, CustomBot)
            async with bot:
                self.assertFalse(bot._http.is_closed)
            self.assertTrue(bot._http.is_closed)


class RunPollingTests(unittest.TestCase):
    def test_forwards_timeout_and_advanced_options(self):
        bot = AsyncMock(spec=bt.Bot)
        router = bt.Router()
        store = AsyncMock(spec=bt.OffsetStore)
        on_error = AsyncMock()
        with patch("batoon.router._poll_loop", new_callable=AsyncMock) as start:
            bt.run_polling(bot, router, timeout=45, offset_store=store, on_error=on_error)
        start.assert_awaited_once_with(bot, router, timeout=45, offset_store=store, on_error=on_error,
                                      store_methods=(store.load, store.save))
        bot.__aenter__.assert_awaited_once()
        bot.__aexit__.assert_awaited_once()

    def test_default_timeout_preserves_legacy_call(self):
        bot = AsyncMock(spec=bt.Bot)
        router = bt.Router()
        with patch("batoon.router._poll_loop", new_callable=AsyncMock) as start:
            bt.run_polling(bot, router)
        start.assert_awaited_once_with(bot, router, offset_store=None, timeout=20, on_error=None)

    def test_full_beginner_setup_with_real_router_and_mock_bale(self):
        requests = []

        def fake_bale(request):
            method = request.url.path.rsplit("/", 1)[-1]
            params = json.loads(request.content)
            requests.append((method, params))
            if method == "getWebhookInfo":
                result = {"url": ""}
            elif method == "getMe":
                result = {"username": "ExampleBot"}
            elif method == "getUpdates":
                if "offset" in params:
                    return httpx.Response(429, json={
                        "ok": False, "error_code": 429, "description": "stop test",
                    })
                result = [{"update_id": 10, "message": {
                    "message_id": 11, "chat": {"id": 42, "type": "private"},
                    "text": "/start",
                }}]
            elif method == "sendMessage":
                result = {"message_id": 12, "chat": {"id": 42, "type": "private"},
                          "text": params["text"]}
            else:
                self.fail(f"Unexpected API request: {method}")
            return httpx.Response(200, json={"ok": True, "result": result})

        async def setup():
            async with httpx.AsyncClient(transport=httpx.MockTransport(fake_bale)) as http:
                with patch.dict(os.environ, {"BALE_BOT_TOKEN": "SYNTHETIC"}, clear=True):
                    async with bt.Bot.from_env(http_client=http) as bot:
                        router = bt.Router()

                        @router.command("start")
                        async def start(message):
                            await message.reply("سلام!")

                        with self.assertRaises(bt.APIError):
                            await bt.start_polling(bot, router, timeout=45)

        asyncio.run(setup())
        self.assertEqual(requests, [
            ("getWebhookInfo", {}),
            ("getMe", {}),
            ("getUpdates", {"timeout": 45}),
            ("sendMessage", {"chat_id": 42, "text": "سلام!", "reply_to_message_id": 11}),
            ("getUpdates", {"timeout": 45, "offset": 11}),
        ])

    def test_invalid_timeout_leaves_owned_client_open_and_performs_no_api_request(self):
        env = {}
        if os.name == "nt":
            env["SystemRoot"] = os.environ["SystemRoot"]  # Required by Windows TLS initialization.
        with patch.dict(os.environ, env, clear=True):
            bot = bt.Bot("SYNTHETIC")
        self.addCleanup(lambda: asyncio.run(bot.aclose()))
        bot.call = AsyncMock()
        with self.assertRaisesRegex(ValueError, "timeout"):
            bt.run_polling(bot, bt.Router(), timeout=0)
        bot.call.assert_not_awaited()
        self.assertFalse(bot._http.is_closed)


if __name__ == "__main__":
    unittest.main()
