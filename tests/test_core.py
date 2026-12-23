"""Offline regression tests for the public Batoon API (no real bot token)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

import batoon as bt


def message_update(update_id, text, **extra):
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id + 100,
            "chat": {"id": 42, "type": "private"},
            "from": {"id": 7},
            "text": text,
            **extra,
        },
    }


class StopPolling(Exception):
    """Deliberately end the otherwise infinite polling loop."""


class PollingTests(unittest.IsolatedAsyncioTestCase):
    def bot(self, side_effect):
        bot = AsyncMock(spec=bt.Bot)
        bot.call.side_effect = side_effect
        bot.get_me.return_value = {"username": "TestBot"}
        return bot

    async def test_sorts_deduplicates_and_saves_next_offset(self):
        bot = self.bot([{"url": ""}, [
            {"update_id": 12}, {"update_id": 9}, {"update_id": 11},
            {"update_id": 11},
        ], StopPolling()])
        router = AsyncMock(spec=bt.Router)
        store = AsyncMock(spec=bt.OffsetStore)
        store.load.return_value = 10
        with self.assertRaises(StopPolling):
            await bt.start_polling(bot, router, offset_store=store, timeout=5)
        self.assertEqual(
            [call.args[1]["update_id"] for call in router.dispatch.await_args_list],
            [11, 12],
        )
        self.assertEqual([call.args[0] for call in store.save.await_args_list], [12, 13])
        self.assertEqual(bot.call.await_args_list[-1].kwargs, {"timeout": 5, "offset": 13})

    async def test_handler_failure_does_not_acknowledge_update(self):
        bot = self.bot([{"url": ""}, [{"update_id": 15}]])
        router = AsyncMock(spec=bt.Router)
        error = ValueError("bad handler")
        router.dispatch.side_effect = error
        store = AsyncMock(spec=bt.OffsetStore)
        store.load.return_value = 15
        report = AsyncMock()
        with self.assertRaises(ValueError) as raised:
            await bt.start_polling(bot, router, offset_store=store, on_error=report)
        self.assertIs(raised.exception, error)
        report.assert_awaited_once_with(15, error)
        store.save.assert_not_awaited()

    async def test_reporter_failure_preserves_original_exception(self):
        bot = self.bot([{"url": ""}, [{"update_id": 16}]])
        router = AsyncMock(spec=bt.Router)
        error = ValueError("original")
        reporter_error = RuntimeError("reporter")
        router.dispatch.side_effect = error
        report = AsyncMock(side_effect=reporter_error)
        with self.assertRaises(ValueError) as raised:
            await bt.start_polling(bot, router, on_error=report)
        self.assertIs(raised.exception, error)
        self.assertIs(raised.exception.__cause__, reporter_error)

    async def test_reporter_failure_preserves_existing_handler_causal_chain(self):
        for chain in ("explicit", "implicit", "suppressed"):
            with self.subTest(chain=chain):
                bot = self.bot([{"url": ""}, [{"update_id": 16}]])
                router = AsyncMock(spec=bt.Router)
                root_error = KeyError("handler root cause")
                error = ValueError("handler failure")
                error.__context__ = root_error
                if chain in ("explicit", "suppressed"):
                    error.__cause__ = root_error if chain == "explicit" else None
                original_cause = error.__cause__
                original_suppression = error.__suppress_context__
                router.dispatch.side_effect = error
                report = AsyncMock(side_effect=RuntimeError("synthetic-private-report"))
                store = AsyncMock(spec=bt.OffsetStore)
                store.load.return_value = 16
                with self.assertRaises(ValueError) as raised:
                    await bt.start_polling(bot, router, offset_store=store, on_error=report)
                self.assertIs(raised.exception, error)
                self.assertIs(error.__cause__, original_cause)
                self.assertIs(error.__context__, root_error)
                self.assertIs(error.__suppress_context__, original_suppression)
                self.assertEqual(error.__notes__, ["The polling on_error handler also failed."])
                report.assert_awaited_once_with(16, error)
                store.save.assert_not_awaited()

    async def test_reporter_reraising_same_error_does_not_self_chain(self):
        bot = self.bot([{"url": ""}, [{"update_id": 15}]])
        router = AsyncMock(spec=bt.Router)
        error = ValueError("original")
        original_cause = KeyError("underlying")
        error.__cause__ = original_cause
        router.dispatch.side_effect = error
        store = AsyncMock(spec=bt.OffsetStore)
        store.load.return_value = 15
        report = AsyncMock(side_effect=error)
        with self.assertRaises(ValueError) as raised:
            await bt.start_polling(bot, router, offset_store=store, on_error=report)
        self.assertIs(raised.exception, error)
        self.assertIs(raised.exception.__cause__, original_cause)
        report.assert_awaited_once_with(15, error)
        store.save.assert_not_awaited()
        self.assertEqual(bot.call.await_count, 2)

    async def test_active_webhook_prevents_polling(self):
        bot = self.bot([{"url": "https://example.invalid/webhook"}])
        with self.assertRaisesRegex(RuntimeError, "webhook"):
            await bt.start_polling(bot, AsyncMock(spec=bt.Router))
        bot.get_me.assert_not_awaited()

    async def test_invalid_timeout_rejected_before_api_request(self):
        bot = self.bot([])
        with self.assertRaises(ValueError):
            await bt.start_polling(bot, AsyncMock(spec=bt.Router), timeout=0)
        bot.call.assert_not_awaited()

    async def test_gateway_http_response_retry_policy(self):
        scenarios = (
            # A successful second poll is processed using the original cursor.
            ("recovery", [(502, "html"), (200, "update")], StopPolling, [1]),
            ("limit", [(502, "html"), (503, "list"), (502, "empty"), (503, "html")],
             bt.APIError, [1, 2, 4]),
            ("429 html", [(429, "html")], bt.APIError, []),
            ("429 json", [(429, "error")], bt.APIError, []),
            ("invalid success", [(200, "html")], bt.ResponseError, []),
            ("non-object success", [(200, "list")], bt.ResponseError, []),
        )
        for name, attempts, error_type, delays in scenarios:
            with self.subTest(name=name):
                offsets = []
                store = AsyncMock(spec=bt.OffsetStore)
                store.load.return_value = 17
                router = AsyncMock(spec=bt.Router)

                def transport(request):
                    method = request.url.path.rsplit("/", 1)[-1]
                    if method in {"getWebhookInfo", "getMe"}:
                        return httpx.Response(200, json={"ok": True, "result": {"url": ""} if method == "getWebhookInfo" else {}})
                    self.assertEqual(method, "getUpdates")
                    offsets.append(json.loads(request.content)["offset"])
                    if len(offsets) > len(attempts):
                        raise StopPolling
                    status, body = attempts[len(offsets) - 1]
                    if body == "update":
                        return httpx.Response(status, json={"ok": True, "result": [{"update_id": 17}]})
                    if body == "error":
                        return httpx.Response(status, json={"ok": False, "error_code": status})
                    return httpx.Response(status, text={"html": "<html>TEST_TOKEN</html>",
                                                        "list": "[]", "empty": ""}[body])

                async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
                    with patch("batoon.router.asyncio.sleep", new_callable=AsyncMock) as sleep:
                        with self.assertRaises(error_type) as ctx:
                            await bt.start_polling(bt.Bot("TEST_TOKEN", http_client=http),
                                                   router, offset_store=store)
                self.assertEqual([c.args[0] for c in sleep.await_args_list], delays)
                self.assertNotIn("TEST_TOKEN", str(ctx.exception))
                if name == "recovery":
                    self.assertEqual(offsets, [17, 17, 18])
                    router.dispatch.assert_awaited_once()
                    store.save.assert_awaited_once_with(18)
                else:
                    self.assertEqual(offsets, [17] * len(attempts))
                    router.dispatch.assert_not_awaited()
                    store.save.assert_not_awaited()
                    if isinstance(ctx.exception, bt.APIError):
                        self.assertEqual(ctx.exception.status_code, attempts[-1][0])
                        expected_code = 429 if name == "429 json" else None
                        self.assertEqual(ctx.exception.error_code, expected_code)

    async def test_retry_backoff_is_bounded(self):
        bot = self.bot([{"url": ""}, *[bt.NetworkError("offline") for _ in range(4)]])
        with patch("batoon.router.asyncio.sleep", new_callable=AsyncMock) as sleep:
            with self.assertRaises(bt.NetworkError):
                await bt.start_polling(bot, AsyncMock(spec=bt.Router))
        self.assertEqual([call.args[0] for call in sleep.await_args_list], [1, 2, 4])

    async def test_api_429_is_not_retried(self):
        bot = self.bot([{"url": ""}, bt.APIError(429, 429, "rate limited")])
        with patch("batoon.router.asyncio.sleep", new_callable=AsyncMock) as sleep:
            with self.assertRaises(bt.APIError):
                await bt.start_polling(bot, AsyncMock(spec=bt.Router))
        sleep.assert_not_awaited()


class RouterTests(unittest.IsolatedAsyncioTestCase):
    async def test_command_alias_args_and_case(self):
        router = bt.Router()
        handler = AsyncMock()
        router.command("start", aliases=("hello",))(handler)
        await router.dispatch(AsyncMock(spec=bt.Bot), message_update(1, "/HELLO@TestBot  sample"), username="testbot")
        handler.assert_awaited_once()
        self.assertEqual(handler.await_args.args[0].command_args, "sample")

    async def test_command_targeted_at_another_bot_is_not_dispatched_as_command(self):
        router = bt.Router()
        command, fallback = AsyncMock(), AsyncMock()
        router.command("start")(command)
        router.on_message(fallback)
        await router.dispatch(AsyncMock(spec=bt.Bot), message_update(1, "/start@other"), username="testbot")
        command.assert_not_awaited()
        fallback.assert_awaited_once()

    async def test_message_filters_first_match_and_fallback(self):
        router = bt.Router()
        first, second, fallback = AsyncMock(), AsyncMock(), AsyncMock()
        router.on_message(bt.filters.chat_type("private") & bt.filters.text(contains="hi", ignore_case=True))(first)
        router.on_message(bt.filters.text)(second)
        router.on_message(fallback)
        bot = AsyncMock(spec=bt.Bot)
        await router.dispatch(bot, message_update(1, "HI"))
        await router.dispatch(bot, message_update(2, "other"))
        await router.dispatch(bot, message_update(3, None))
        for handler in (first, second, fallback):
            handler.assert_awaited_once()

    async def test_text_prefix_and_suffix_match_literals_and_use_normal_routing_order(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        handler, general = AsyncMock(), AsyncMock()
        trigger = bt.filters.text(starts_with="STRASSE ", contains="پرونده",
                                  ends_with=".PDF", ignore_case=True)
        app.on_message(trigger)(handler)
        app.on_message(bt.filters.text)(general)
        for index, text in enumerate((
            "Straße پرونده.pdf", " Straße پرونده.pdf", "Straße پروندهXpdf",
            "Straße گزارش.pdf", "Straße پرونده.pdf ", None,
        ), 1):
            await app.dispatch(message_update(index, text))
        handler.assert_awaited_once()
        self.assertEqual(handler.await_args.args[0].text, "Straße پرونده.pdf")
        self.assertEqual(general.await_count, 4)
        self.assertFalse(bot.mock_calls)

    def test_text_factory_preserves_literal_and_empty_patterns_with_and_semantics(self):
        bot = AsyncMock(spec=bt.Bot)

        def matches(condition, text):
            msg = bt.Message.from_dict(bot, message_update(1, text)["message"])
            return condition.matches(msg)

        text = bt.filters.text
        for condition in (text, text(), text(None, contains=None), text(contains=""),
                          text(starts_with="", ends_with="")):
            self.assertTrue(matches(condition, " متن "))
            self.assertTrue(matches(condition, ""))
            self.assertFalse(matches(condition, None))
        self.assertTrue(matches(text(""), ""))
        self.assertFalse(matches(text(""), " "))
        self.assertTrue(matches(text("سلام 👋", starts_with="سلام", ends_with="👋"), "سلام 👋"))
        self.assertFalse(matches(text("سلام 👋", ends_with="👋🏽"), "سلام 👋"))
        self.assertTrue(matches(text(starts_with="[🌱"), "[🌱سلام"))
        self.assertFalse(matches(text(starts_with="é", ignore_case=True), "e\u0301"))
        self.assertFalse(matches(text(ends_with=".PDF"), "name.pdf"))

    def test_text_factory_rejects_wrong_types_before_registration_or_dispatch(self):
        create = bt.filters.text
        class InvalidPattern:
            def __repr__(self):
                raise AssertionError("invalid pattern must not be displayed")

        bad = InvalidPattern()
        for argument in ("value", "contains", "starts_with", "ends_with"):
            for invalid in (bad, 42, True, ("one", "two"), b"raw"):
                with self.subTest(argument=argument), self.assertRaisesRegex(TypeError, argument):
                    create(**{argument: invalid})
        for invalid in (bad, 1, 0, "false", None):
            with self.assertRaisesRegex(TypeError, "ignore_case"):
                create("text", ignore_case=invalid)

    async def test_id_allowlists_limit_an_app_route_to_selected_senders_and_chats(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        handler, fallback = AsyncMock(), AsyncMock()
        admins, chats = [7, 8, 8], [42, -100]
        app.on_message(bt.filters.sender_ids(*admins) & bt.filters.chat_ids(*chats))(handler)
        app.on_message(fallback)
        admins.clear()
        chats.append(99)
        for index, (chat, sender, extra) in enumerate((
            (42, {"id": 7}, {}), (-100, {"id": 8}, {}),
            (42, {"id": 9}, {}), (99, {"id": 7}, {}),
            (42, None, {"forward_from": {"id": 7}}),
            (42, {"id": 7}, {"sender_chat": {"id": 7}}),
            (42, {"id": 7}, {"sender_chat": {"bad": True}}),
            (42, {"id": 7.0}, {}), (42, {"id": True}, {}),
        ), 1):
            fields = {"chat": {"id": chat}, "from": sender, **extra}
            await app.dispatch(message_update(index, "راهنما", **fields))
        self.assertEqual([call.args[0].update_id for call in handler.await_args_list], [1, 2])
        self.assertEqual([call.args[0].update_id for call in fallback.await_args_list], list(range(3, 10)))
        self.assertFalse(bot.mock_calls)

    def test_id_allowlists_empty_and_invalid_ids_fail_closed(self):
        bot = AsyncMock(spec=bt.Bot)
        msg = bt.Message.from_dict(bot, message_update(1, "test")["message"])
        self.assertFalse(bt.filters.sender_ids().matches(msg))
        self.assertFalse(bt.filters.chat_ids().matches(msg))
        self.assertTrue(bt.filters.sender_id(value=7).matches(msg))
        self.assertTrue(bt.filters.chat_id(value=42).matches(msg))
        for factory in (bt.filters.sender_ids, bt.filters.chat_ids):
            for value in (True, 7.0, "7", None, [7]):
                with self.subTest(factory=factory.__name__, value=value):
                    with self.assertRaises(TypeError):
                        factory(7, value)
        for supplied in (True, 1.0):
            with self.subTest(supplied=supplied):
                # Simulate an invalid typed input rather than the guarded Update parser.
                with patch.object(bt.Message, "chat", bt.Chat(supplied)):
                    self.assertFalse(bt.filters.chat_ids(1).matches(msg))
                    self.assertFalse(bt.filters.chat_id(value=1).matches(msg))
                with patch.object(bt.Message, "sender", bt.User(supplied)):
                    self.assertFalse(bt.filters.sender_ids(1).matches(msg))

    def test_caption_is_distinct_from_text_and_preserves_empty_and_literal_options(self):
        bot = AsyncMock(spec=bt.Bot)
        caption = bt.filters.caption

        def msg(text=None, **fields):
            return bt.Message.from_dict(bot, message_update(1, text, **fields)["message"])

        self.assertFalse(caption.matches(msg(text="caption")))
        for malformed in (None, 1, False, [], {}):
            self.assertFalse(caption.matches(msg(caption=malformed)))
            self.assertFalse(caption(contains="").matches(msg(caption=malformed)))
        empty = msg(caption="")
        self.assertTrue(caption.matches(empty))
        self.assertTrue(caption().matches(empty))
        self.assertTrue(caption("").matches(empty))
        label = msg(caption="Straße: پرونده🌱.pdf")
        self.assertFalse(bt.filters.text.matches(label))
        self.assertFalse(caption("").matches(label))
        self.assertTrue(caption(starts_with="STRASSE:", contains="🌱", ends_with=".PDF",
                                ignore_case=True).matches(label))
        self.assertFalse(caption(starts_with="STRASSE:", ends_with=".pdf").matches(label))
        self.assertFalse(caption(contains="🌱", ends_with="؟").matches(label))
        self.assertTrue(caption("Straße: پرونده🌱.pdf", ends_with=".pdf").matches(label))
        for field, value in (("value", 7), ("contains", []), ("starts_with", True),
                             ("ends_with", b"suffix"), ("ignore_case", 1)):
            with self.subTest(field=field), self.assertRaisesRegex(TypeError, field):
                caption(**{field: value})

    def test_caption_composes_with_existing_media_filters_without_changing_exact_option(self):
        bot = AsyncMock(spec=bt.Bot)
        video = {"file_id": "test", "file_unique_id": "stable", "width": 64, "height": 48, "duration": 0}
        msg = bt.Message.from_dict(bot, message_update(1, None, caption="تأیید: گزارش", video=video)["message"])
        f = bt.filters
        self.assertTrue((f.video & f.caption(starts_with="تأیید:")).matches(msg))
        self.assertTrue((f.photo | f.caption).matches(msg))
        self.assertFalse((f.video & ~f.caption).matches(msg))
        self.assertTrue(f.video(caption="تأیید: گزارش").matches(msg))
        self.assertFalse(f.video(caption="تأیید:").matches(msg))

    async def test_callback_specific_and_fallback(self):
        router = bt.Router()
        specific, fallback = AsyncMock(), AsyncMock()
        router.callback("confirm")(specific)
        router.on_callback(fallback)
        bot = AsyncMock(spec=bt.Bot)
        await router.dispatch(bot, {"update_id": 1, "callback_query": {"id": "synthetic-1", "data": "confirm"}})
        await router.dispatch(bot, {"update_id": 2, "callback_query": {"id": "synthetic-2", "data": "other"}})
        specific.assert_awaited_once()
        fallback.assert_awaited_once()


class APIClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_first_bot_routes_start_and_replies_in_same_thread(self):
        requests = []

        async def transport(request):
            requests.append((request.url.path, json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 201,
                "chat": {"id": 42, "type": "private"},
                "text": "سلام!",
            }})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            async with bt.Bot("TEST_TOKEN", http_client=http) as bot:
                router = bt.Router()

                @router.command("start")
                async def start(message):
                    await message.reply("سلام!")

                await router.dispatch(bot, message_update(1, "/start", message_thread_id=3))
            self.assertFalse(http.is_closed, "injected clients remain caller-owned")
        self.assertEqual(requests, [("/botTEST_TOKEN/sendMessage", {
            "chat_id": 42, "text": "سلام!", "reply_to_message_id": 101,
            "message_thread_id": 3,
        })])

    async def test_network_errors_do_not_expose_token(self):
        def transport(request):
            raise httpx.ConnectError("simulated " + str(request.url), request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            with self.assertRaises(bt.NetworkError) as raised:
                await bt.Bot("TEST_TOKEN", http_client=http).get_me()
        self.assertNotIn("TEST_TOKEN", str(raised.exception))

    async def test_api_error_redacts_token(self):
        def transport(request):
            return httpx.Response(400, json={"ok": False, "error_code": 400, "description": "bad TEST_TOKEN"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            with self.assertRaises(bt.APIError) as raised:
                await bt.Bot("TEST_TOKEN", http_client=http).get_me()
        self.assertEqual(raised.exception.status_code, 400)
        self.assertNotIn("TEST_TOKEN", str(raised.exception))

    async def test_invalid_json_is_response_error(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, text="not json")
        )) as http:
            with self.assertRaises(bt.ResponseError):
                await bt.Bot("TEST_TOKEN", http_client=http).get_me()

    async def test_get_updates_read_timeout_exceeds_poll_duration(self):
        observed = []

        def transport(request):
            observed.append(request.extensions["timeout"]["read"])
            return httpx.Response(200, json={"ok": True, "result": []})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            await bt.Bot("TEST_TOKEN", http_client=http).call("getUpdates", timeout=40)
        self.assertEqual(observed, [45])


class OffsetStoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_offset_survives_reopening_real_sqlite_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "offset.sqlite3"
            store = bt.SQLiteOffsetStore(path)
            self.assertIsNone(await store.load())
            await store.save(12)
            restored = bt.SQLiteOffsetStore(path)
            self.assertEqual(await restored.load(), 12)
            await restored.save(21)
            self.assertEqual(await bt.SQLiteOffsetStore(path).load(), 21)


class KeyboardTests(unittest.TestCase):
    def test_keyboard_fluent_syntax_and_payload(self):
        keyboard = bt.InlineKeyboard().row(bt.InlineButton.callback("تأیید", "confirm", style="success"))
        self.assertEqual(keyboard.to_dict(), {"inline_keyboard": [[{
            "text": "تأیید", "callback_data": "confirm", "style": "success",
        }]]})

    def test_inline_rows_reject_reply_buttons_and_strings_without_appending(self):
        valid = bt.InlineButton.callback("تأیید", "confirm")
        keyboard = bt.InlineKeyboard().row(valid)
        before = keyboard.to_dict()
        for bad in (bt.KeyboardButton("پیگیری"), "پیگیری"):
            with self.subTest(type=type(bad)):
                with self.assertRaisesRegex(TypeError, "InlineButton"):
                    bt.InlineRow(bad)
                with self.assertRaisesRegex(TypeError, "InlineButton"):
                    keyboard.row(bad)
                with self.assertRaisesRegex(TypeError, "InlineButton"):
                    keyboard.row(valid, bad)
                self.assertEqual(keyboard.to_dict(), before)

        reply_button = bt.KeyboardButton("پیگیری")
        self.assertEqual(bt.ReplyKeyboardMarkup().row(reply_button, "بازگشت").to_dict(),
                         {"keyboard": [[{"text": "پیگیری"}, "بازگشت"]]})

    def test_inline_keyboard_requires_inline_rows_and_keeps_subclasses_and_empty_markup(self):
        class CustomButton(bt.InlineButton):
            pass

        class CustomRow(bt.InlineRow):
            pass

        button = CustomButton.callback("تأیید", "confirm")
        row = CustomRow(button)
        for bad in (button, [button], "پیگیری", bt.ReplyKeyboardMarkup().row("پیگیری")):
            with self.subTest(type=type(bad)), self.assertRaisesRegex(TypeError, "InlineRow"):
                bt.InlineKeyboard(row, bad)
        keyboard = bt.InlineKeyboard(row)
        self.assertIs(keyboard.row(button), keyboard)
        self.assertEqual(keyboard.to_dict(), {"inline_keyboard": [[button.to_dict()]] * 2})
        self.assertEqual(bt.InlineKeyboard().to_dict(), {"inline_keyboard": []})
        for buttons in ((), (button,) * 5):
            with self.assertRaisesRegex(ValueError, "1 to 4"):
                keyboard.row(*buttons)
        self.assertEqual(len(keyboard.to_dict()["inline_keyboard"]), 2)
        self.assertEqual(len(bt.InlineRow(*((button,) * 4)).to_list()), 4)

    def test_inline_callback_data_validates_utf8_bytes_without_altering_text(self):
        def direct(label, data):
            return bt.InlineButton(label, callback_data=data)

        for make in (bt.InlineButton.callback, direct):
            for data in ("x", "x" * 64, "ش" * 32, "🦊" * 16, "item:fa:۱۲", " "):
                with self.subTest(data=data):
                    self.assertEqual(make("راهنما", data).to_dict(), {"text": "راهنما", "callback_data": data})
            for data in ("", "x" * 65, "ش" * 33, "🦊" * 16 + "x"):
                with self.subTest(data=data), self.assertRaisesRegex(ValueError, "1 to 64 UTF-8 bytes"):
                    make("راهنما", data)
            for data in (True, 42, b"item:42"):
                with self.subTest(data=data), self.assertRaisesRegex(TypeError, "must be a string"):
                    make("راهنما", data)
            with self.assertRaisesRegex(ValueError, "valid UTF-8 text") as caught:
                make("راهنما", "synthetic-private\ud800")
            self.assertNotIn("synthetic-private", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)

        with self.assertRaisesRegex(TypeError, "must be a string"):
            bt.InlineButton.callback("راهنما", None)
        direct_link = bt.InlineButton("پیوند", url="https://example.invalid", callback_data=None)
        self.assertEqual(direct_link.to_dict(), {"text": "پیوند", "url": "https://example.invalid"})

    def test_inline_copy_text_validates_strings_and_counts_characters_not_bytes(self):
        def direct(label, value):
            return bt.InlineButton(label, copy_value=value)

        for make in (bt.InlineButton.copy_text, direct):
            for value in ("x", "a" * 256, "ش" * 256, "🦊" * 256, " e\u0301 فارسی "):
                with self.subTest(value=value):
                    self.assertEqual(make("کپی", value).to_dict(),
                                     {"text": "کپی", "copy_text": {"text": value}})
            for value in ("", "a" * 257, "🦊" * 257):
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, "1 and 256 characters"):
                    make("کپی", value)
            for value in (True, 42, b"a", ["نمونه"], ("نمونه",)):
                with self.subTest(type=type(value)), self.assertRaisesRegex(TypeError, "must be a string"):
                    make("کپی", value)
            with self.assertRaisesRegex(ValueError, "valid Unicode") as caught:
                make("کپی", "synthetic-private\ud800")
            self.assertNotIn("synthetic-private", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)

        with self.assertRaisesRegex(TypeError, "must be a string"):
            bt.InlineButton.copy_text("کپی", None)
        direct_callback = bt.InlineButton("راهنما", callback_data="help", copy_value=None)
        self.assertEqual(direct_callback.to_dict(), {"text": "راهنما", "callback_data": "help"})

    def test_disabled_inline_flag_cannot_bypass_exactly_one_action(self):
        for flag in (-1, 0, 1, 0.0, 1.0, None, "synthetic-private-flag"):
            for actions in ({}, {"callback_data": "x"},
                            {"callback_data": "x", "url": "https://example.invalid"}):
                with self.subTest(flag=type(flag), actions=len(actions)):
                    with self.assertRaisesRegex(TypeError, "is_disabled must be a boolean") as caught:
                        bt.InlineButton("نمونه", is_disabled=flag, **actions)
                    self.assertNotIn("synthetic-private-flag", str(caught.exception))

        self.assertEqual(bt.InlineButton("نمونه", is_disabled=True).to_dict(),
                         {"text": "نمونه", "disabled": {}})
        self.assertEqual(bt.InlineButton.disabled("نمونه").to_dict(),
                         {"text": "نمونه", "disabled": {}})
        self.assertEqual(bt.InlineButton("نمونه", callback_data="x", is_disabled=False).to_dict(),
                         {"text": "نمونه", "callback_data": "x"})
        for flag, actions in (
            (True, {"callback_data": "x"}),
            (False, {"callback_data": "x", "url": "https://example.invalid"}),
            (False, {}),
        ):
            with self.assertRaisesRegex(ValueError, "exactly one action"):
                bt.InlineButton("نمونه", is_disabled=flag, **actions)

    def test_rejects_invalid_button_actions_and_http_miniapp(self):
        with self.assertRaises(ValueError):
            bt.InlineButton("bad", callback_data="a", url="https://example.invalid")
        with self.assertRaises(ValueError):
            bt.InlineButton.web_app("bad", "http://example.invalid")


if __name__ == "__main__":
    unittest.main()
