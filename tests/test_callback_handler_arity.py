"""Deferred offline regression coverage for callback handler arity diagnostics."""
import unittest
from functools import partial
from unittest.mock import AsyncMock

import batoon as bt


class CallbackHandlerArityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def event(self, data, index=1):
        return {"update_id": index, "callback_query": {"id": f"fixture-{index}", "data": data}}

    async def test_bad_group_signature_cannot_replace_the_existing_route(self):
        app = bt.App(self.bot)
        existing = AsyncMock()
        app.callback_group("private-callback-group")(existing)

        async def missing_value(callback):
            raise AssertionError("not a registered handler")

        async def extra_positional(callback, value, third):
            raise AssertionError("not a registered handler")

        async def extra_keyword(callback, value, *, third):
            raise AssertionError("not a registered handler")

        async def keyword_only_value(callback, *, value):
            raise AssertionError("not a registered handler")

        for invalid in (missing_value, extra_positional, extra_keyword, keyword_only_value):
            with self.assertRaisesRegex(TypeError, r"callback_group handler must accept \(callback, value\)") as caught:
                app.callback_group("private-callback-group")(invalid)
            self.assertNotIn("private-callback-group", str(caught.exception))
        await app.dispatch(self.event("private-callback-group:17"))
        existing.assert_awaited_once()
        self.assertEqual(existing.await_args.args[1], "17")
        self.assertEqual(self.bot.mock_calls, [])

    async def test_malformed_exact_or_fallback_signatures_do_not_overwrite(self):
        app = bt.App(self.bot)
        exact, fallback = AsyncMock(), AsyncMock()
        app.callback("button")(exact)
        app.on_callback(fallback)

        async def extra(callback, value):
            raise AssertionError("not a registered handler")

        async def keyword_only(*, callback):
            raise AssertionError("not a registered handler")

        async def none():
            raise AssertionError("not a registered handler")

        for invalid in (extra, keyword_only, none):
            with self.assertRaisesRegex(TypeError, r"^callback handler must accept \(callback\)"):
                app.callback("button")(invalid)
            with self.assertRaisesRegex(TypeError, r"^on_callback handler must accept \(callback\)"):
                app.on_callback(invalid)
        await app.dispatch(self.event("button"))
        await app.dispatch(self.event("other", index=2))
        exact.assert_awaited_once()
        fallback.assert_awaited_once()

    async def test_message_filters_never_replace_existing_callback_routes(self):
        app = bt.App(self.bot)
        exact, grouped, fallback = AsyncMock(), AsyncMock(), AsyncMock()
        app.callback("button")(exact)
        app.callback_group("item")(grouped)
        app.on_callback(fallback)
        for invalid in (bt.filters.text, bt.filters.private, bt.filters.chat_type,
                        partial(bt.filters.regex, "x")):
            for register in (app.callback("button"), app.callback_group("item"), app.on_callback):
                with self.assertRaisesRegex(TypeError, "does not accept message filters"):
                    register(invalid)
        for index, data in enumerate(("button", "item:42", "other"), 1):
            await app.dispatch(self.event(data, index))
        exact.assert_awaited_once()
        grouped.assert_awaited_once()
        self.assertEqual(grouped.await_args.args[1], "42")
        fallback.assert_awaited_once()

    async def test_async_generator_functions_and_bound_methods_cannot_replace_routes(self):
        app = bt.App(self.bot)
        exact, grouped, fallback = AsyncMock(), AsyncMock(), AsyncMock()
        app.callback("button")(exact)
        app.callback_group("item")(grouped)
        app.on_callback(fallback)

        async def stream(callback, value=None):
            yield value

        class Streams:
            async def handle(self, callback, value=None):
                yield value

        bound = Streams().handle
        before = app.describe_routes()
        for register in (app.callback("button"), app.callback_group("item"), app.on_callback):
            for invalid in (stream, bound, partial(stream), partial(bound, value=42)):
                with self.assertRaisesRegex(TypeError, "not an async generator"):
                    register(invalid)
        self.assertEqual(app.describe_routes(), before)
        for index, data in enumerate(("button", "item:42", "other"), 1):
            await app.dispatch(self.event(data, index))
        exact.assert_awaited_once()
        grouped.assert_awaited_once()
        fallback.assert_awaited_once()

    async def test_custom_awaitable_filter_subclass_can_be_a_callback_adapter(self):
        app = bt.App(self.bot)
        seen = AsyncMock()

        def unused_filter(message):
            raise AssertionError("callback adapter predicate must not be evaluated")

        class CallbackAdapter(bt.filters.MessageFilter):
            async def __call__(self, callback):
                await seen(callback.data)

        adapter = CallbackAdapter(unused_filter)
        app.callback("direct")(adapter)
        app.callback("partial")(partial(adapter))
        await app.dispatch(self.event("direct"))
        await app.dispatch(self.event("partial", index=2))
        self.assertEqual([call.args for call in seen.await_args_list], [("direct",), ("partial",)])

    async def test_callback_key_mistaken_for_fallback_handler_has_targeted_hint(self):
        app = bt.App(self.bot)
        fallback = AsyncMock()
        app.on_callback(fallback)
        for register in (app.on_callback, app.router.on_callback, app.on_callback()):
            with self.assertRaisesRegex(TypeError, r"Use callback\('key'\)") as caught:
                register("synthetic-private-key")
            self.assertNotIn("synthetic-private-key", str(caught.exception))
        self.assertEqual(app.callback_route_for("synthetic-private-key"), "fallback")
        await app.dispatch(self.event("synthetic-private-key"))
        fallback.assert_awaited_once()
        self.assertFalse(self.bot.mock_calls)

    async def test_empty_parentheses_callback_only_changes_fallback_when_applied(self):
        app = bt.App(self.bot)
        exact, old, updated = AsyncMock(), AsyncMock(), AsyncMock()
        app.callback("button")(exact)
        app.on_callback(old)
        decorator = app.on_callback()
        self.assertEqual(app.callback_route_for("other"), "fallback")
        await app.dispatch(self.event("other"))
        old.assert_awaited_once()
        for invalid in (None, bt.filters.text):
            with self.assertRaises(TypeError):
                decorator(invalid)
        self.assertIs(decorator(updated), updated)
        await app.dispatch(self.event("button", index=2))
        await app.dispatch(self.event("other", index=3))
        exact.assert_awaited_once()
        updated.assert_awaited_once()
        self.assertEqual(old.await_count, 1)

    async def test_bound_methods_defaults_variadics_and_awaitable_wrappers_still_work(self):
        app = bt.App(self.bot)
        seen = AsyncMock()

        class Adapter:
            async def grouped(self, callback, value, /, optional="default", *, audit=False):
                await seen("group", value, optional, audit)

        async def fallback(*args, **kwargs):
            await seen("fallback", args[0].data)

        def exact(callback):
            return seen("exact", callback.data)

        async def with_topic(topic, callback):
            await seen(topic, callback.data)

        app.callback_group("item")(Adapter().grouped)
        app.on_callback(fallback)
        app.callback("exact")(exact)
        app.callback("partial")(partial(with_topic, "partial"))

        async def stream(callback):
            yield callback

        class StreamAdapter(partial):
            async def __call__(self, callback):
                async for value in self.func(callback):
                    await seen("adapted", value.data)

        app.callback("adapted")(StreamAdapter(stream))
        seen.assert_not_called()
        for index, data in enumerate(("item:17", "other", "exact", "partial", "adapted"), 1):
            await app.dispatch(self.event(data, index))
        self.assertEqual([call.args for call in seen.await_args_list], [
            ("group", "17", "default", False), ("fallback", "other"),
            ("exact", "exact"), ("partial", "partial"), ("adapted", "adapted"),
        ])
