"""Ordinary dispatch traversal keeps the diagnostic selection and snapshot semantics."""
import unittest

import httpx
import batoon as bt


class RouterDispatchNoReportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def forbidden(_):
            raise AssertionError("Local routing must not call the provider.")
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(forbidden), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic", http_client=self.http)

    def raw(self, text, *, edited=False):
        return {
            "update_id": 1,
            "edited_message" if edited else "message": {
                "message_id": 1, "chat": {"id": 42, "type": "private"}, "text": text,
            },
        }

    async def test_mixed_route_order_and_explicit_diagnostic_position(self):
        router = bt.Router()
        calls = []

        class CustomFilter(bt.filters.MessageFilter):
            def matches(self, message):
                calls.append("second-filter")
                return message.text == "hello"

        @router.on_message(bt.filters.MessageFilter(lambda message: calls.append("first-filter") is not None))
        async def first(_):
            calls.append("first-handler")

        @router.on_message(CustomFilter(lambda _: False))
        async def second(_):
            calls.append("second-handler")

        @router.on_message(bt.filters.MessageFilter(lambda message: calls.append("late-filter") is not None))
        async def third(_):
            calls.append("third-handler")

        @router.on_message()
        async def fallback(_):
            calls.append("fallback")

        update = bt.Update.from_dict(self.bot, self.raw("hello"))
        await router.dispatch(self.bot, update)
        self.assertEqual(calls, ["first-filter", "second-filter", "second-handler"])
        calls.clear()
        route = router.message_route_for(update.message)
        self.assertEqual(route.filter_position, 2)
        self.assertEqual(calls, ["first-filter", "second-filter"])
        calls.clear()
        await router.dispatch(self.bot, self.raw("unmatched"))
        self.assertEqual(calls, ["first-filter", "second-filter", "late-filter", "fallback"])

    async def test_snapshot_late_registration_applies_only_to_following_dispatch(self):
        router = bt.Router()
        calls = []
        added = False

        def register_late(message):
            nonlocal added
            calls.append("registering-filter")
            if not added:
                added = True
                @router.on_message(bt.filters.text("later"))
                async def late(_):
                    calls.append("late-handler")
            return False

        @router.on_message(bt.filters.MessageFilter(register_late))
        async def first(_):
            self.fail("false predicate must not invoke handler")

        @router.on_message()
        async def fallback(_):
            calls.append("fallback")

        await router.dispatch(self.bot, self.raw("later"))
        self.assertEqual(calls, ["registering-filter", "fallback"])
        calls.clear()
        await router.dispatch(self.bot, self.raw("later"))
        self.assertEqual(calls, ["registering-filter", "late-handler"])

    async def test_edited_lane_and_predicate_exception(self):
        router = bt.Router()
        calls = []

        @router.on_edited_message(bt.filters.text("edited"))
        async def edit(_):
            calls.append("edited")

        @router.on_message(bt.filters.text("edited"))
        async def ordinary(_):
            calls.append("ordinary")

        def failing(_):
            calls.append("exception-predicate")
            raise RuntimeError("ordinary predicate exception")

        @router.on_edited_message(bt.filters.MessageFilter(failing))
        async def never(_):
            self.fail("failed predicate must not invoke handler")

        await router.dispatch(self.bot, self.raw("edited", edited=True))
        self.assertEqual(calls, ["edited"])
        with self.assertRaisesRegex(RuntimeError, "ordinary predicate exception"):
            await router.dispatch(self.bot, self.raw("other", edited=True))
        self.assertEqual(calls, ["edited", "exception-predicate"])
