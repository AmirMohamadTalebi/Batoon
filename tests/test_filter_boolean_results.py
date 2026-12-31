"""Exact bool fast path preserves public predicate selection and adapter behavior."""

import itertools
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class _Decision:
    def __init__(self, value, calls):
        self.value = value
        self.calls = calls

    def __bool__(self):
        self.calls.append("truth")
        return self.value


class FilterBooleanResultsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.message = bt.Message(7, bt.Chat(42, "private"), "سلام", {}, self.bot)

    def test_direct_filter_keeps_exact_result_and_never_truth_tests_adapted_result(self):
        calls = []
        for returned in (True, False, 0, 1, None, [], {}, _Decision(True, calls), _Decision(False, calls)):
            predicate = bt.filters.MessageFilter(lambda message, result=returned: result)
            self.assertIs(predicate.matches(self.message), returned)
        self.assertEqual(calls, [])
        self.assertFalse(self.bot.mock_calls)

    def test_boolean_composition_preserves_order_and_short_circuit(self):
        for left, right in itertools.product((True, False), repeat=2):
            for mode in ("and", "or", "any", "all"):
                calls = []
                def first(message):
                    self.assertIs(message, self.message)
                    calls.append("first")
                    return left
                def second(message):
                    self.assertIs(message, self.message)
                    calls.append("second")
                    return right
                a, b = bt.filters.MessageFilter(first), bt.filters.MessageFilter(second)
                if mode == "and":
                    condition = a & b
                elif mode == "or":
                    condition = a | b
                elif mode == "any":
                    condition = bt.filters.any_of(a, b)
                else:
                    condition = bt.filters.all_of(a, b)
                conjunction = mode in ("and", "all")
                self.assertIs(condition.matches(self.message),
                              (left and right) if conjunction else (left or right))
                self.assertEqual(calls, ["first", "second"] if left is conjunction else ["first"])
        self.assertTrue((~bt.filters.text("خداحافظ")).matches(self.message))

    async def test_mixed_route_preview_dispatch_and_edited_selection(self):
        for edited in (False, True):
            for permit in (False, True):
                calls = []
                decisions = _Decision(permit, calls)

                class LegacyFilter(bt.filters.MessageFilter):
                    def matches(inner_self, message):
                        self.assertIs(message, self.message)
                        calls.append("legacy")
                        return decisions

                async def exact(message):
                    self.assertIs(message, self.message)
                    calls.append("exact-handler")

                async def legacy(message):
                    self.assertIs(message, self.message)
                    calls.append("legacy-handler")

                router = bt.Router()
                register = router.on_edited_message if edited else router.on_message
                register(bt.filters.text("خداحافظ"))(exact)
                register(LegacyFilter(lambda _: False))(legacy)
                register(bt.filters.text("سلام"))(exact)
                route = router.message_route_for(self.message, edited=edited)
                self.assertEqual(route.filter_position, 2 if permit else 3)
                self.assertEqual(calls, ["legacy", "truth"])
                calls.clear()
                update = bt.Update(1, None if edited else self.message, {}, None,
                                   edited_message=self.message if edited else None)
                await router.dispatch(self.bot, update)
                self.assertEqual(calls, ["legacy", "truth", "legacy-handler" if permit else "exact-handler"])
        self.assertFalse(self.bot.mock_calls)
