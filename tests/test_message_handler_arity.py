"""Deferred offline regression coverage for message handler arity diagnostics."""
import unittest
from functools import partial
from unittest.mock import AsyncMock

import batoon as bt


class MessageHandlerArityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def event(self, text, *, index=1, edited=False):
        key = "edited_message" if edited else "message"
        return {"update_id": index, key: {"message_id": index, "chat": {"id": 5}, "text": text}}

    async def test_invalid_plain_handler_cannot_replace_command_and_alias(self):
        app = bt.App(self.bot)
        original = AsyncMock()
        app.command("private-command", aliases="guide", description="راهنما")(original)
        before = app.describe_routes()
        menu = app.command_menu()

        async def args_are_not_injected(message, query):
            raise AssertionError("not a registered handler")

        async def keyword_only(*, message):
            raise AssertionError("not a registered handler")

        for invalid in (args_are_not_injected, keyword_only):
            with self.assertRaisesRegex(TypeError, r"^command handler must accept \(message\)") as caught:
                app.command("private-command", aliases=("guide", "later"))(invalid)
            self.assertNotIn("private-command", str(caught.exception))
        self.assertEqual(app.describe_routes(), before)
        self.assertEqual(app.command_menu(), menu)
        await app.dispatch(self.event("/guide"))
        original.assert_awaited_once()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_invalid_filtered_and_general_handlers_leave_normal_and_edited_routes_unchanged(self):
        app = bt.App(self.bot)
        normal, edited, filtered, filtered_edit = (AsyncMock() for _ in range(4))
        app.on_message(normal)
        app.on_edited_message(edited)
        app.on_message(bt.filters.text("x"))(filtered)
        app.on_edited_message(bt.filters.text("x"))(filtered_edit)
        before = app.describe_routes()

        async def needs_keyword(message, *, required):
            raise AssertionError("not a registered handler")

        for decorate in (app.on_message, app.on_edited_message):
            with self.assertRaisesRegex(TypeError, r"handler must accept \(message\)"):
                decorate(needs_keyword)
            with self.assertRaisesRegex(TypeError, r"handler must accept \(message\)"):
                decorate(bt.filters.text("y"))(needs_keyword)
        self.assertEqual(app.describe_routes(), before)
        for index, (text, is_edited) in enumerate((
            ("x", False), ("y", False), ("x", True), ("y", True),
        ), 1):
            await app.dispatch(self.event(text, index=index, edited=is_edited))
        for existing in (normal, edited, filtered, filtered_edit):
            existing.assert_awaited_once()

    async def test_async_generator_handler_rejected_without_changing_message_routes(self):
        app = bt.App(self.bot)
        command, normal, edited = AsyncMock(), AsyncMock(), AsyncMock()
        app.command("help")(command)
        app.on_message(normal)
        app.on_edited_message(edited)

        async def stream(message):
            yield message

        before = app.describe_routes()
        for register in (
            app.command("help"), app.on_message, app.on_edited_message,
            app.on_message(bt.filters.text("x")), app.on_edited_message(bt.filters.text("x")),
            app.on_pre_checkout_query,
        ):
            with self.assertRaisesRegex(TypeError, "not an async generator"):
                register(stream)
        self.assertEqual(app.describe_routes(), before)
        await app.dispatch(self.event("/help"))
        await app.dispatch(self.event("x", index=2))
        await app.dispatch(self.event("x", index=3, edited=True))
        command.assert_awaited_once()
        normal.assert_awaited_once()
        edited.assert_awaited_once()

    async def test_bound_and_class_methods_with_defaults_and_opaque_wrappers_still_dispatch(self):
        app, child = bt.App(self.bot), bt.Router()
        seen = AsyncMock()

        class Handlers:
            async def command(self, message, prefix="default"):
                await seen("command", message.command_args, prefix)

            @classmethod
            async def edited(cls, message, /, *, title="default"):
                await seen("edited", message.text, title)

        async def precise(label, message):
            await seen(label, message.text)

        def fallback(*args, **kwargs):
            return seen("fallback", args[0].text)

        child.command("where")(Handlers().command)
        child.on_edited_message(Handlers.edited)
        child.on_message(bt.filters.text("x"))(partial(precise, "partial"))
        app.include_router(child)
        app.on_message(fallback)
        seen.assert_not_called()
        for index, (text, edited) in enumerate((
            ("/where args", False), ("x", False), ("extra", False), ("updated", True),
        ), 1):
            await app.dispatch(self.event(text, index=index, edited=edited))
        self.assertEqual([call.args for call in seen.await_args_list], [
            ("command", "args", "default"), ("partial", "x"), ("fallback", "extra"),
            ("edited", "updated", "default"),
        ])
