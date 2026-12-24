import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

import batoon as bt


def message(update_id, text):
    return {"update_id": update_id, "message": {
        "message_id": update_id,
        "chat": {"id": 42, "type": "private"}, "text": text,
    }}


class AppRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_app_rejects_token_or_router_before_creating_components(self):
        class CustomBot(bt.Bot):
            pass

        for invalid in ("synthetic-private-token", b"synthetic-private-token", None, bt.Router(),
                        bt.Bot, CustomBot, bt.Router):
            with self.subTest(kind=type(invalid).__name__), patch.object(httpx.AsyncClient, "__init__", \
                    side_effect=AssertionError("must not create a client")):
                with self.assertRaisesRegex(TypeError, "App expects a Bot instance") as caught:
                    bt.App(invalid)
                self.assertIn("App.from_env()", str(caught.exception))
                self.assertNotIn("synthetic-private-token", str(caught.exception))

    async def test_app_rejects_unconstructed_components_before_reading_token(self):
        bot = AsyncMock(spec=bt.Bot)
        class CustomRouter(bt.Router):
            pass

        cases = (
            ({"router": bt.Router}, "Router instance"),
            ({"router": "synthetic-private-router"}, "Router instance"),
            ({"router": CustomRouter}, "Router instance"),
            ({"router": {"synthetic-private-router": True}}, "Router instance"),
            ({"router": object()}, "Router instance"),
            ({"router": False}, "Router instance"),
            ({"state_store": bt.SQLiteStateStore}, "store instance"),
            ({"state_store": bt.MemoryStateStore}, "store instance"),
            ({"state_store": "synthetic-private-store"}, "store instance"),
        )
        with patch.object(bt.Bot, "from_env", side_effect=AssertionError("must not read token")) as factory:
            for params, diagnostic in cases:
                for make in (lambda: bt.App(bot, **params), lambda: bt.App.from_env(**params)):
                    with self.assertRaisesRegex(TypeError, diagnostic) as caught:
                        make()
                    self.assertNotIn("synthetic-private", str(caught.exception))
            factory.assert_not_called()
        router = CustomRouter()
        class CustomStore:
            async def get(self, chat_id, user_id):
                return None
            async def set(self, chat_id, user_id, state, *, data=None):
                pass
            async def clear(self, chat_id, user_id):
                return False
        store = CustomStore()
        app = bt.App(bot, router=router, state_store=store)
        self.assertIs(app.router, router)
        self.assertIs(app.state, store)
        mock_router = AsyncMock(spec=bt.Router)
        with patch.object(bt.Bot, "from_env", return_value=bot):
            self.assertIs(bt.App.from_env(router=router).router, router)
            self.assertIs(bt.App.from_env(router=mock_router).router, mock_router)
        # A user-defined structural store with static async methods can still
        # supply its class object; reject only unconstructed known stores.
        class StaticStore:
            @staticmethod
            async def get(chat_id, user_id):
                return None
            @staticmethod
            async def set(chat_id, user_id, state, *, data=None):
                pass
            @staticmethod
            async def clear(chat_id, user_id):
                return False
        self.assertIs(bt.App(bot, state_store=StaticStore).state, StaticStore)
        class NamedCustomStore(str, CustomStore):
            pass
        named = NamedCustomStore("synthetic")
        self.assertIs(bt.App(bot, state_store=named).state, named)
        self.assertFalse(bot.mock_calls)

    async def test_shares_existing_bot_and_router_without_duplicate_dispatch(self):
        bot = AsyncMock(spec=bt.Bot)
        router = bt.Router()
        app = bt.App(bot, router=router)
        command, callback = AsyncMock(), AsyncMock()
        app.command("start", aliases=("hello",), filter=bt.filters.chat_id(42))(command)
        router.callback("yes")(callback)
        self.assertIs(app.bot, bot)
        self.assertIs(app.router, router)
        await router.dispatch(bot, message(1, "/hello@TestBot"), username="testbot")
        await app.dispatch({"update_id": 2, "callback_query": {"id": "test", "data": "yes"}})
        command.assert_awaited_once()
        callback.assert_awaited_once()

    def test_project_store_bundle_guides_to_state_before_bot_setup(self):
        bot = AsyncMock(spec=bt.Bot)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.db"
            stores = bt.ProjectStores.sqlite(path, project_key="fixture")
            with patch.object(bt.Bot, "from_env", side_effect=AssertionError("must not read token")) as factory:
                for make in (lambda: bt.App(bot, state_store=stores),
                             lambda: bt.App.from_env(state_store=stores)):
                    with self.assertRaisesRegex(TypeError, r"state_store expects stores\.state"):
                        make()
                factory.assert_not_called()
            self.assertIs(bt.App(bot, state_store=stores.state).state, stores.state)
            self.assertFalse(path.exists())
            self.assertEqual(bot.mock_calls, [])

    async def test_project_store_parts_are_not_interchangeable(self):
        bot = AsyncMock(spec=bt.Bot)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic-private-database"
            stores = bt.ProjectStores.sqlite(path, project_key="fixture")
            with patch.object(bt.Bot, "from_env", side_effect=AssertionError("must not read token")) as factory:
                for wrong, hint in ((stores.offsets, "offsets"), (stores.receipts, "receipts")):
                    for make in (lambda: bt.App(bot, state_store=wrong),
                                 lambda: bt.App.from_env(state_store=wrong)):
                        with self.assertRaisesRegex(TypeError, rf"state_store expects stores\.state.*{hint}") as caught:
                            make()
                        self.assertNotIn(path.name, str(caught.exception))
                factory.assert_not_called()
            app = bt.App(bot, state_store=stores.state)
            for wrong in (stores, stores.state, stores.receipts, bt.MemoryStateStore()):
                with self.assertRaisesRegex(TypeError, r"offset_store expects stores\.offsets"):
                    await app.start(offset_store=wrong)
                with self.assertRaisesRegex(TypeError, r"offset_store expects stores\.offsets"):
                    await asyncio.to_thread(app.run, offset_store=wrong)
            with self.assertRaisesRegex(TypeError, "SQLiteOffsetStore instance"):
                await app.start(offset_store=bt.SQLiteOffsetStore)
            self.assertFalse(path.exists())
            self.assertEqual(bot.mock_calls, [])

    async def test_empty_parentheses_register_only_when_applied_and_preserve_filtered_precedence(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        old, old_edit, new, new_edit, filtered = (AsyncMock() for _ in range(5))
        app.on_message(old)
        app.on_edited_message(old_edit)
        app.on_message(bt.filters.text("yes"))(filtered)
        before = app.describe_routes().to_dict()
        normal_decorator = app.on_message()
        edited_decorator = app.router.on_edited_message()
        self.assertEqual(app.describe_routes().to_dict(), before)
        await app.dispatch(message(1, "no"))
        await app.dispatch({"update_id": 2, "edited_message": message(2, "no")["message"]})
        old.assert_awaited_once()
        old_edit.assert_awaited_once()
        for register in (app.on_message, app.on_edited_message, normal_decorator, edited_decorator):
            with self.assertRaises(TypeError):
                register(None)
        with self.assertRaises(TypeError):
            normal_decorator(bt.filters.text)
        self.assertEqual(app.describe_routes().to_dict(), before)
        self.assertIs(normal_decorator(new), new)
        self.assertIs(edited_decorator(new_edit), new_edit)
        await app.dispatch(message(3, "yes"))
        await app.dispatch(message(4, "no"))
        await app.dispatch({"update_id": 5, "edited_message": message(5, "yes")["message"]})
        filtered.assert_awaited_once()
        new.assert_awaited_once()
        new_edit.assert_awaited_once()
        self.assertEqual((old.await_count, old_edit.await_count), (1, 1))

    async def test_explicit_empty_decorator_can_register_a_dual_interface_adapter_as_fallback(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        seen = AsyncMock()

        def unused_filter(message):
            raise AssertionError("explicit fallback must execute adapter, not its predicate")

        class Adapter(bt.filters.MessageFilter):
            async def __call__(self, message):
                await seen(message.text)

        adapter = Adapter(unused_filter)
        self.assertIs(app.on_message()(adapter), adapter)
        self.assertTrue(app.route_summary().message_fallback)
        self.assertEqual(app.route_summary().message_filters, 0)
        await app.dispatch(message(1, "synthetic"))
        seen.assert_awaited_once_with("synthetic")

    async def test_message_and_callback_decorators_preserve_router_precedence(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        filtered, fallback, registered, other = (AsyncMock() for _ in range(4))
        self.assertIs(app.on_message(bt.filters.text("yes"))(filtered), filtered)
        self.assertIs(app.on_message(fallback), fallback)
        self.assertIs(app.callback("ok")(registered), registered)
        self.assertIs(app.on_callback(other), other)
        await app.dispatch(message(1, "yes"))
        await app.dispatch(message(2, "no"))
        await app.dispatch({"update_id": 3, "callback_query": {"id": "a", "data": "ok"}})
        await app.dispatch({"update_id": 4, "callback_query": {"id": "b", "data": "other"}})
        for handler in (filtered, fallback, registered, other):
            handler.assert_awaited_once()

    async def test_apps_have_separate_routers_by_default(self):
        first = bt.App(AsyncMock(spec=bt.Bot))
        second = bt.App(AsyncMock(spec=bt.Bot))
        handler = AsyncMock()
        first.command("start")(handler)
        await second.dispatch(message(1, "/start"))
        self.assertIsNot(first.router, second.router)
        handler.assert_not_awaited()

    async def test_dispatch_rejects_other_bot_before_any_handler(self):
        a, b = AsyncMock(spec=bt.Bot), AsyncMock(spec=bt.Bot)
        app = bt.App(b)
        handler = AsyncMock()
        app.on_message(handler)
        app.on_callback(handler)
        for data in (message(70, "hello"), {"update_id": 71, "callback_query": {"id": "c"}}):
            update = bt.Update.from_dict(a, data)
            for dispatch in (app.dispatch, lambda event: app.router.dispatch(b, event)):
                with self.subTest(update_id=update.update_id, dispatch=dispatch):
                    with self.assertRaisesRegex(ValueError, "different Bot"):
                        await dispatch(update)
        handler.assert_not_awaited()
        self.assertFalse(a.mock_calls)
        self.assertFalse(b.mock_calls)

    async def test_event_origin_and_same_bot_dispatch(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        seen = []
        bot.send_text.return_value = bt.Message.from_dict(bot, message(90, "outbound")["message"])
        bot.call.return_value = True

        @app.on_message
        async def greet(msg):
            seen.append(("message", msg.update_id))
            self.assertIsNone((await msg.reply("hi")).update_id)

        @app.on_callback
        async def clicked(query):
            seen.append(("callback", query.update_id))
            self.assertIsNone(query.message.update_id)
            await query.answer()

        data = message(70, "hi")
        data["message"]["message_id"] = 3
        callback = {"update_id": 71, "callback_query": {"id": "c", "message": data["message"]}}
        for payload in (data, callback):
            await app.dispatch(payload)
            await app.dispatch(bt.Update.from_dict(bot, payload))
        self.assertEqual(seen, [("message", 70)] * 2 + [("callback", 71)] * 2)
        self.assertEqual(bot.send_text.await_count, 2)
        self.assertEqual(bot.call.await_count, 2)
        independent = bt.Message.from_dict(bot, data["message"])
        self.assertIsNone(independent.update_id)
        # Existing positional model constructors remain valid.
        self.assertIsNone(bt.Message(3, independent.chat, "hi", data["message"], bot).update_id)
        self.assertIsNone(bt.CallbackQuery("c", None, {}, bot).update_id)

    async def test_explicit_close_and_injected_http_client_ownership(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"ok": True, "result": {"id": 1}})
        )) as http:
            with patch.dict(os.environ, {"DEMO_TOKEN": "SYNTHETIC"}, clear=True):
                app = bt.App.from_env("DEMO_TOKEN", http_client=http)
            self.assertEqual(await app.bot.get_me(), {"id": 1})
            await app.aclose()
            self.assertFalse(http.is_closed)

    async def test_start_closes_owned_http_and_forwards_options(self):
        env = {"BALE_BOT_TOKEN": "SYNTHETIC"}
        if os.name == "nt":
            env["SystemRoot"] = os.environ["SystemRoot"]  # Required by Windows TLS initialization.
        with patch.dict(os.environ, env, clear=True):
            app = bt.App.from_env()
        store, on_error = AsyncMock(spec=bt.OffsetStore), AsyncMock()
        with patch("batoon.router._poll_loop", new_callable=AsyncMock) as start:
            await app.start(timeout=35, offset_store=store, on_error=on_error)
        start.assert_awaited_once_with(app.bot, app.router, timeout=35, offset_store=store, on_error=on_error,
                                      store_methods=(store.load, store.save))
        self.assertTrue(app.bot._http.is_closed)

    async def test_missing_environment_token_fails_before_network(self):
        with patch.dict(os.environ, {}, clear=True), patch("batoon.client.httpx.AsyncClient") as client:
            with self.assertRaisesRegex(ValueError, "BALE_BOT_TOKEN"):
                bt.App.from_env()
            client.assert_not_called()


class AppRunTests(unittest.TestCase):
    def test_run_forwards_options_and_keeps_legacy_bot_router(self):
        app = bt.App(AsyncMock(spec=bt.Bot))
        store, on_error = AsyncMock(spec=bt.OffsetStore), AsyncMock()
        with patch("batoon.app.run_polling") as run:
            app.run(timeout=45, offset_store=store, on_error=on_error)
        run.assert_called_once_with(app.bot, app.router, timeout=45, offset_store=store, on_error=on_error)

    def test_real_app_run_from_env_with_offline_http(self):
        requests = []

        def fake_bale(request):
            method = request.url.path.rsplit("/", 1)[-1]
            params = json.loads(request.content)
            requests.append((method, params))
            if method == "getWebhookInfo":
                result = {"url": ""}
            elif method == "getMe":
                result = {"username": "TestBot"}
            elif method == "getUpdates":
                if "offset" in params:
                    return httpx.Response(429, json={"ok": False, "description": "end test"})
                result = [message(1, "/start")]
            elif method == "sendMessage":
                result = {"message_id": 2, "chat": {"id": 42, "type": "private"}, "text": params["text"]}
            else:
                self.fail(method)
            return httpx.Response(200, json={"ok": True, "result": result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake_bale))
        try:
            with patch.dict(os.environ, {"BALE_BOT_TOKEN": "SYNTHETIC"}, clear=True):
                app = bt.App.from_env(http_client=http)

            @app.command("start")
            async def start(message):
                await message.reply("سلام!")

            with self.assertRaises(bt.APIError):
                app.run()
            self.assertFalse(http.is_closed)
        finally:
            asyncio.run(http.aclose())
        self.assertEqual(requests, [
            ("getWebhookInfo", {}), ("getMe", {}), ("getUpdates", {"timeout": 20}),
            ("sendMessage", {"chat_id": 42, "text": "سلام!", "reply_to_message_id": 1}),
            ("getUpdates", {"timeout": 20, "offset": 2}),
        ])


if __name__ == "__main__":
    unittest.main()
