"""Deferred offline regressions for atomic message handler registration diagnostics."""
import unittest
from functools import wraps
from unittest.mock import AsyncMock

import batoon as bt


class MessageHandlerRegistrationBoundaryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def event(self, *, index=1, edited=False):
        key = "edited_message" if edited else "message"
        return {"update_id": index, key: {"message_id": index, "chat": {"id": 5}, "text": "نمونه"}}

    async def test_uninvoked_factories_do_not_replace_normal_or_edited_fallback(self):
        app = bt.App(self.bot)
        normal, edited = AsyncMock(), AsyncMock()
        app.on_message(normal)
        app.on_edited_message(edited)
        before = app.describe_routes()
        for decorate in (app.on_message, app.on_edited_message, app.router.on_message, app.router.on_edited_message):
            for factory in (bt.filters.chat_type, bt.filters.entity, bt.filters.Regex,
                            bt.filters.forwarded_from, bt.filters.sender_id, bt.filters.MessageFilter):
                with self.subTest(factory=factory), self.assertRaisesRegex(TypeError, "Call it first"):
                    decorate(factory)
        self.assertEqual(app.describe_routes(), before)
        await app.dispatch(self.event())
        await app.dispatch(self.event(index=2, edited=True))
        normal.assert_awaited_once()
        edited.assert_awaited_once()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_invalid_fallback_or_filtered_handler_leaves_registry_unchanged(self):
        app = bt.App(self.bot)
        normal, edited = AsyncMock(), AsyncMock()
        app.on_message(bt.filters.text)(normal)
        app.on_edited_message(bt.filters.text)(edited)
        before = app.describe_routes()
        for decorate in (app.on_message, app.on_edited_message):
            for invalid in (None, 42, "not a handler"):
                with self.assertRaisesRegex(TypeError, "callable message handler"):
                    decorate(invalid)
                with self.assertRaisesRegex(TypeError, "callable message handler"):
                    decorate(bt.filters.text)(invalid)
            with self.assertRaisesRegex(TypeError, "Call it first"):
                decorate(bt.filters.text)(bt.filters.regex)
        self.assertEqual(app.describe_routes(), before)
        await app.dispatch(self.event())
        await app.dispatch(self.event(index=2, edited=True))
        normal.assert_awaited_once()
        edited.assert_awaited_once()

    async def test_legitimate_callable_wrappers_and_default_direct_replacement_still_work(self):
        app = bt.App(self.bot)
        sink, previous = AsyncMock(), AsyncMock()

        @wraps(bt.filters.chat_type)
        async def handler(message):
            await sink("normal", message)

        # A wrapper can legitimately return an awaitable without being an async function itself.
        def edited_handler(message):
            return sink("edited", message)

        app.on_message(previous)
        self.assertIs(app.on_message(handler), handler)
        self.assertIs(app.on_edited_message(edited_handler), edited_handler)
        await app.dispatch(self.event())
        await app.dispatch(self.event(index=2, edited=True))
        previous.assert_not_called()
        self.assertEqual([call.args[0] for call in sink.await_args_list], ["normal", "edited"])
