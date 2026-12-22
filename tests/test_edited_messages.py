"""Targeted offline tests for opt-in edited-message routing."""
import json
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt


def edited_update(update_id=18, text="زمان جدید", **fields):
    return {
        "update_id": update_id,
        "edited_message": {
            "message_id": 7,
            "chat": {"id": 42, "type": "private"},
            "text": text,
            **fields,
        },
    }


class EditedMessageTests(unittest.IsolatedAsyncioTestCase):
    async def test_app_filters_and_fallbacks_are_separate_from_new_commands(self):
        app = bt.App(AsyncMock(spec=bt.Bot))
        calls = []

        @app.command("book")
        async def book(message):
            calls.append(("command", message.text, message.update_id))

        @app.on_message
        async def new_message(message):
            calls.append(("new", message.text, message.update_id))

        @app.on_edited_message(bt.filters.text("/book"))
        async def edited_command_text(message):
            calls.append(("edited exact", message.text, message.update_id))

        @app.on_edited_message(bt.filters.text)
        async def edited_text(message):
            calls.append(("edited text", message.text, message.update_id))

        @app.on_edited_message
        async def any_edit(message):
            calls.append(("edited fallback", message.caption, message.update_id))

        await app.dispatch(edited_update(1, "/book"))
        await app.dispatch(edited_update(2, "زمان جدید"))
        await app.dispatch(edited_update(3, None, caption="شرح جدید"))
        await app.dispatch({"update_id": 4, "message": edited_update(text="/book")["edited_message"]})
        await app.dispatch({"update_id": 5, "message": edited_update(text="ثبت اول")["edited_message"]})
        self.assertEqual(calls, [
            ("edited exact", "/book", 1),
            ("edited text", "زمان جدید", 2),
            ("edited fallback", "شرح جدید", 3),
            ("command", "/book", 4),
            ("new", "ثبت اول", 5),
        ])

    async def test_opt_in_and_old_update_constructor(self):
        app = bt.App(AsyncMock(spec=bt.Bot))
        handler = AsyncMock()
        app.on_message(handler)
        await app.dispatch(edited_update())
        handler.assert_not_awaited()
        legacy = bt.Update(1, None, {}, None)
        self.assertIsNone(legacy.edited_message)
        self.assertEqual(bt.Update.__match_args__, ("update_id", "message", "raw", "callback_query"))

    async def test_malformed_edit_is_ignored_without_discarding_raw(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        handler = AsyncMock()
        app.on_edited_message(handler)
        for malformed in (None, "unexpected", {}, {"message_id": 9}, {"message_id": True, "chat": {"id": 1}}):
            with self.subTest(malformed=malformed):
                raw = {"update_id": 18, "edited_message": malformed}
                update = bt.Update.from_dict(bot, raw)
                self.assertIs(update.raw, raw)
                self.assertIsNone(update.edited_message)
                await app.dispatch(update)
        handler.assert_not_awaited()

    async def test_bot_ownership_check_preserves_update_provenance(self):
        owner = AsyncMock(spec=bt.Bot)
        other = AsyncMock(spec=bt.Bot)
        handler = AsyncMock()
        app = bt.App(other)
        app.on_edited_message(handler)
        update = bt.Update.from_dict(owner, edited_update(0))
        self.assertIsNotNone(update.edited_message)
        self.assertEqual(update.edited_message.update_id, 0)
        self.assertEqual(update.edited_message.message_id, 7)
        self.assertIsNone(update.message)
        with self.assertRaisesRegex(ValueError, "different Bot"):
            await app.dispatch(update)
        handler.assert_not_awaited()

        await app.dispatch(bt.Update.from_dict(other, edited_update(0)))
        self.assertEqual(handler.await_count, 1)
        self.assertEqual(handler.await_args.args[0].update_id, 0)

    async def test_edited_message_keeps_original_chat_message_and_thread_for_reply(self):
        calls = []

        def handle(request: httpx.Request) -> httpx.Response:
            self.assertTrue(request.url.path.endswith("/sendMessage"))
            calls.append(json.loads(request.content))
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 20, "chat": {"id": 42}, "text": "اصلاح دریافت شد",
            }})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            app = bt.App(bt.Bot("synthetic-token", http_client=http))

            @app.on_edited_message
            async def acknowledge(message):
                self.assertEqual(message.update_id, 18)
                sent = await message.reply("اصلاح دریافت شد")
                self.assertIsNone(sent.update_id)

            await app.dispatch(edited_update(message_thread_id=6))

        self.assertEqual(calls, [{
            "chat_id": 42, "text": "اصلاح دریافت شد", "reply_to_message_id": 7, "message_thread_id": 6,
        }])

    async def test_router_receives_edited_event_from_polling_and_advances_offset(self):
        class StopPolling(Exception):
            pass

        bot = AsyncMock(spec=bt.Bot)
        bot.call.side_effect = [{"url": ""}, [edited_update(8)], StopPolling()]
        bot.get_me.return_value = {"username": "TestBot"}
        router = bt.Router()
        edited = AsyncMock()
        router.on_edited_message(edited)
        with self.assertRaises(StopPolling):
            await bt.start_polling(bot, router)
        self.assertEqual(edited.await_count, 1)
        self.assertEqual(edited.await_args.args[0].update_id, 8)
        self.assertEqual(bot.call.await_args.kwargs, {"offset": 9, "timeout": 20})
