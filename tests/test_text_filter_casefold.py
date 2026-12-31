"""Regression fixtures for eager folding of bounded immutable text patterns."""
import itertools
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

import batoon as bt


def original_match(content, value, contains, starts_with, ends_with, ignore_case):
    """Previous runtime-only normalization order and result."""
    if not isinstance(content, str):
        return False

    def normalize(text):
        return text.casefold() if ignore_case else text

    actual = normalize(content)
    return (
        (value is None or actual == normalize(value))
        and (contains is None or normalize(contains) in actual)
        and (starts_with is None or actual.startswith(normalize(starts_with)))
        and (ends_with is None or actual.endswith(normalize(ends_with)))
    )


class TextFilterCasefoldTests(unittest.TestCase):
    def test_case_sensitive_pattern_identity_and_short_circuit_order(self):
        calls = []

        class Pattern(str):
            def casefold(self):
                raise AssertionError("case-sensitive match must not normalize patterns")

        class Content(str):
            def __eq__(self, other):
                calls.append(("equals", other))
                return other is exact

            def __contains__(self, other):
                calls.append(("contains", other))
                return other is part

            def startswith(self, other):
                calls.append(("startswith", other))
                return other is beginning

            def endswith(self, other):
                calls.append(("endswith", other))
                return other is ending

        exact, part, beginning, ending = map(Pattern, ("abc", "b", "a", "c"))
        for which in ("text", "caption"):
            calls.clear()
            msg = SimpleNamespace(**{which: Content("abc")})
            factory = getattr(bt.filters, which)
            self.assertTrue(factory(exact, contains=part, starts_with=beginning, ends_with=ending).matches(msg))
            self.assertEqual([name for name, _ in calls], ["equals", "contains", "startswith", "endswith"])
            for (_, observed), expected in zip(calls, (exact, part, beginning, ending)):
                self.assertIs(observed, expected)
            calls.clear()
            distinct = Pattern("abc")
            self.assertFalse(factory(distinct, contains=part, starts_with=beginning, ends_with=ending).matches(msg))
            self.assertEqual(len(calls), 1)
            self.assertIs(calls[0][1], distinct)

    def test_literal_differential(self):
        literals = (None, "", "Straße", "STRASSE", "İ", "i\u0307",
                    "Σ", "ς", "كتاب", "ﬃ")
        received = (*literals, "ffi", "\ud800", 42, False)
        comparisons = 0
        for expected in itertools.product(literals, repeat=4):
            value, contains, starts_with, ends_with = expected
            for factory, field in ((bt.filters.text, "text"), (bt.filters.caption, "caption")):
                for ignore_case in (False, True):
                    condition = factory(value, contains=contains, starts_with=starts_with,
                                        ends_with=ends_with, ignore_case=ignore_case)
                    for content in received:
                        message = SimpleNamespace(**{field: content})
                        self.assertEqual(condition.matches(message), original_match(content, *expected, ignore_case))
                        comparisons += 1
        self.assertEqual(comparisons, 560000)

    def test_custom_expected_order_laziness_and_exception(self):
        calls = []

        class Pattern(str):
            def casefold(self):
                calls.append(str(self))
                if self == "raise":
                    raise RuntimeError("expected")
                return super().casefold()

        condition = bt.filters.text(Pattern("a"), contains=Pattern("raise"),
                                    starts_with=Pattern("a"), ignore_case=True)
        self.assertEqual(calls, [])
        self.assertFalse(condition.matches(SimpleNamespace(text=None)))
        self.assertEqual(calls, [])
        self.assertFalse(condition.matches(SimpleNamespace(text="B")))
        self.assertEqual(calls, ["a"])
        with self.assertRaisesRegex(RuntimeError, "expected"):
            condition.matches(SimpleNamespace(text="A"))
        self.assertEqual(calls, ["a", "a", "raise"])

    def test_custom_input_fold_is_dynamic_once(self):
        calls = []

        class Content(str):
            def casefold(self):
                calls.append(str(self))
                return super().casefold()

        condition = bt.filters.text("STRASSE", starts_with="STR", ends_with="SSE",
                                    contains="SS", ignore_case=True)
        for _ in range(2):
            self.assertTrue(condition.matches(SimpleNamespace(text=Content("Straße"))))
        self.assertEqual(calls, ["Straße", "Straße"])

    def test_custom_folded_subclass_observes_fresh_pattern_objects(self):
        for size in (1, 256, 257, 4096, 4097):
            calls, seen = [], []

            class IdentitySensitive(str):
                def compare(self, operation, other):
                    calls.append(operation)
                    fresh = not any(other is previous for previous in seen)
                    seen.append(other)
                    return fresh

                def __eq__(self, other):
                    return self.compare("eq", other)

                def __contains__(self, other):
                    return self.compare("contains", other)

                def startswith(self, other):
                    return self.compare("start", other)

                def endswith(self, other):
                    return self.compare("end", other)

            class Content(str):
                def casefold(self):
                    calls.append("fold")
                    return IdentitySensitive("irrelevant")

            patterns = tuple(c * size for c in "ABCD")
            value, contains, starts_with, ends_with = patterns
            condition = bt.filters.text(value, contains=contains, starts_with=starts_with,
                                        ends_with=ends_with, ignore_case=True)
            content = Content("ignored")
            self.assertEqual([original_match(content, *patterns, True) for _ in range(3)],
                             [True] * 3)
            expected = list(calls)
            calls.clear()
            seen.clear()
            self.assertEqual([condition.matches(SimpleNamespace(text=content)) for _ in range(3)],
                             [True] * 3)
            self.assertEqual(calls, expected)
            self.assertEqual(calls, ["fold", "eq", "contains", "start", "end"] * 3)

    def test_custom_folded_object_can_be_non_string_and_raise(self):
        calls = []

        class Folded:
            def __eq__(self, other):
                calls.append("eq")
                return False

            def __contains__(self, other):
                raise AssertionError("short circuit should skip contains")

        class Content(str):
            def casefold(self):
                calls.append("fold")
                return Folded()

        condition = bt.filters.text("a", contains="b", ignore_case=True)
        self.assertFalse(condition.matches(SimpleNamespace(text=Content("a"))))
        self.assertEqual(calls, ["fold", "eq"])

        class Raising(str):
            def casefold(self):
                raise RuntimeError("dynamic input fold")

        with self.assertRaisesRegex(RuntimeError, "dynamic input fold"):
            condition.matches(SimpleNamespace(text=Raising("a")))

    def test_bounds_and_existing_validation_order(self):
        for size in (255, 256, 257, 4096, 4097):
            expected = "İ" * size
            condition = bt.filters.text(expected, ignore_case=True)
            self.assertTrue(condition.matches(SimpleNamespace(text=expected.casefold())))
            self.assertFalse(condition.matches(SimpleNamespace(text=expected[:-1])))
        with self.assertRaisesRegex(TypeError, "contains must"):
            bt.filters.text(contains=2, ignore_case=1)
        with self.assertRaisesRegex(TypeError, "ignore_case must"):
            bt.filters.text("a", ignore_case=1)

    def test_native_message_text_or_caption_does_not_mix_fields(self):
        bot = AsyncMock(spec=bt.Bot)
        message = bt.Message(7, bt.Chat(42, "private"), "Straße", {"caption": "ABC"}, bot)
        self.assertTrue(bt.filters.text("STRASSE", ignore_case=True).matches(message))
        self.assertTrue(bt.filters.caption("abc", ignore_case=True).matches(message))
        self.assertTrue(bt.filters.text_or_caption("ABC", ignore_case=True).matches(message))
        self.assertFalse(bt.filters.text_or_caption(starts_with="str", ends_with="bc",
                                                   ignore_case=True).matches(message))
        self.assertFalse(bt.filters.text("STRASSE").matches(message))
        self.assertEqual(bot.mock_calls, [])


if __name__ == "__main__":
    unittest.main()
