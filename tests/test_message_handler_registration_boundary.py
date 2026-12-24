"""Deferred offline regressions for atomic message handler registration diagnostics."""
import unittest
from functools import partial, wraps
from types import coroutine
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

    async def test_plain_generators_cannot_replace_handlers_but_legacy_coroutines_work(self):
        app = bt.App(self.bot)
        existing, body = AsyncMock(), AsyncMock()
        app.on_message(existing)
        before = app.describe_routes()

        def not_a_handler(*args):
            body(*args)
            yield None

        for decorate in (app.on_message, app.command("sample"), app.callback("sample")):
            for handler in (not_a_handler, partial(not_a_handler)):
                with self.assertRaisesRegex(TypeError, "not a generator"):
                    decorate(handler)
        self.assertEqual(app.describe_routes(), before)
        body.assert_not_called()
        await app.dispatch(self.event())
        existing.assert_awaited_once()

        @coroutine
        def generator_based_handler(message):
            yield from body(message).__await__()

        self.assertIs(app.on_message(generator_based_handler), generator_based_handler)
        await app.dispatch(self.event(index=2))
        body.assert_awaited_once()

    async def test_prebound_handler_arguments_are_checked_before_replacing_a_route(self):
        app = bt.App(self.bot)
        existing, sink = AsyncMock(), AsyncMock()
        app.on_message(existing)

        async def handler(lane, message, *, enabled):
            await sink(lane, message, enabled)

        for wrapper in (
            partial(handler, enabled=True),  # still missing the Message parameter
            partial(handler, lane="synthetic-private-value", enabled=True),  # supplied twice
            partial(handler, "setup", enabled=True, unknown=True),
        ):
            with self.assertRaisesRegex(TypeError, r"must accept \(message\)") as caught:
                app.on_message(wrapper)
            self.assertNotIn("synthetic-private-value", str(caught.exception))

        sink.assert_not_called()
        await app.dispatch(self.event())
        existing.assert_awaited_once()

        wrapper = partial(handler, "setup", enabled=True)
        self.assertIs(app.on_message(wrapper), wrapper)
        await app.dispatch(self.event(index=2))
        lane, message, enabled = sink.await_args.args
        self.assertEqual((lane, message.message_id, enabled), ("setup", 2, True))

    async def test_callable_instance_preflight_keeps_valid_wrappers_without_resolving_descriptors(self):
        app = bt.App(self.bot)
        existing, sink = AsyncMock(), AsyncMock()
        app.on_message(existing)

        class BadArity:
            async def __call__(self, message, required):
                await sink(message, required)

        class AsyncGenerator:
            async def __call__(self, message):
                await sink(message)
                yield None

        for handler, reason in ((BadArity(), "must accept"), (AsyncGenerator(), "not an async generator")):
            with self.assertRaisesRegex(TypeError, reason):
                app.on_message(handler)
        await app.dispatch(self.event())
        existing.assert_awaited_once()
        sink.assert_not_called()

        class Wrapper:
            def __call__(self, message):
                return sink("wrapper", message)

        class InheritedWrapper(Wrapper):
            pass

        class CallDescriptor:
            def __get__(self, instance, owner):
                looked_up.append(instance)
                return lambda message: sink("descriptor", message)

        class Opaque:
            __call__ = CallDescriptor()

        looked_up = []
        wrapper, opaque = InheritedWrapper(), Opaque()
        self.assertIs(app.on_message(wrapper), wrapper)
        await app.dispatch(self.event(index=2))
        self.assertIs(app.on_message(opaque), opaque)
        self.assertEqual(looked_up, [])
        await app.dispatch(self.event(index=3))
        self.assertEqual(looked_up, [opaque])
        self.assertEqual([call.args[0] for call in sink.await_args_list], ["wrapper", "descriptor"])
