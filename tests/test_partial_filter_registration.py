"""Deferred offline regressions for partially applied SDK filter factories."""
import unittest
from functools import partial, wraps
from unittest.mock import AsyncMock

import batoon as bt


class PartialFilterRegistrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def event(self, *, index=1, text="x", edited=False):
        key = "edited_message" if edited else "message"
        return {"update_id": index, key: {"message_id": index, "chat": {"id": 5}, "text": text}}

    async def test_uninvoked_factories_do_not_replace_fallbacks(self):
        app = bt.App(self.bot)
        normal, edited = AsyncMock(), AsyncMock()
        app.on_message(normal)
        app.on_edited_message(edited)
        before = app.describe_routes()
        for configured in (
            partial(bt.filters.regex, max_length=80),
            partial(bt.filters.Regex, "x", max_length=2),
            partial(bt.filters.entity, "mention"),
            partial(bt.filters.forwarded_from, chat_id=-5),
            partial(bt.filters.text, starts_with="x"),
            bt.filters.sender_chat_ids,
            bt.filters.chat_threads,
            partial(bt.filters.sender_chat_ids, -5),
            partial(bt.filters.chat_threads, (-5, 1)),
            partial(bt.filters.text_or_caption, contains="x"),
            partial(bt.filters.photo, max_width=8),
        ):
            for register in (app.on_message, app.on_edited_message,
                             app.on_message(bt.filters.text), app.command("help")):
                with self.assertRaisesRegex(TypeError, "Call it first"):
                    register(configured)
        self.assertEqual(app.describe_routes(), before)
        await app.dispatch(self.event())
        await app.dispatch(self.event(index=2, edited=True))
        normal.assert_awaited_once()
        edited.assert_awaited_once()

    async def test_configured_filter_can_be_included_and_ready_filters_remain_valid(self):
        app, child = bt.App(self.bot), bt.Router()
        short_regex = partial(bt.filters.regex, max_length=2)
        precise, general = AsyncMock(), AsyncMock()
        child.on_message(short_regex("x"))(precise)
        app.include_router(child)
        app.on_message(bt.filters.text_or_caption)(general)
        await app.dispatch(self.event(text="xx"))
        await app.dispatch(self.event(index=2, text="xxx"))
        precise.assert_awaited_once()
        general.assert_awaited_once()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_user_wrappers_and_custom_partial_subclasses_still_register(self):
        app = bt.App(self.bot)
        seen = AsyncMock()

        @wraps(bt.filters.regex)
        async def handler(message, *, lane):
            await seen(lane, message.text)

        class EditedHandler(partial):
            def __call__(self, message):
                return seen("edited", message.text)

        app.on_message(partial(handler, lane="fresh"))
        app.on_edited_message(EditedHandler(bt.filters.regex))
        await app.dispatch(self.event())
        await app.dispatch(self.event(index=2, text="y", edited=True))
        self.assertEqual([call.args for call in seen.await_args_list], [("fresh", "x"), ("edited", "y")])
