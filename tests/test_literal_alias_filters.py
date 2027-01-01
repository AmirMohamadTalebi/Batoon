"""Independent local literal matching examples and limits."""
from itertools import product
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

import batoon as bt


FACTORIES = (bt.filters.text, bt.filters.caption, bt.filters.text_or_caption)


class LiteralAliasFilterTests(unittest.TestCase):
    def test_native_fields_and_no_combination(self):
        bot = AsyncMock(spec=bt.Bot)
        message = bt.Message(7, bt.Chat(42, "private"), "Help", {"caption": "راهنما"}, bot)
        self.assertTrue(bt.filters.text.one_of("Help", "About").matches(message))
        self.assertTrue(bt.filters.caption.one_of("راهنما", "درباره").matches(message))
        self.assertTrue(bt.filters.text_or_caption.one_of("خانه", "راهنما").matches(message))
        self.assertFalse(bt.filters.text_or_caption.one_of("Helpراهنما").matches(message))
        self.assertFalse(bt.filters.text.one_of("راهنما").matches(message))
        self.assertFalse(bt.filters.caption.one_of("Help").matches(message))
        self.assertEqual(bot.mock_calls, [])

    def test_exact_literal_parity(self):
        values = ("", "Help", "help", " Help", "راهنما", "ك", "ک", "Straße",
                  "STRASSE", "Σ", "ς", "😀", "e\u0301", "é", "a.*", "İ", "i\u0307")
        comparisons = 0
        for factory, aliases, folded in product(FACTORIES, (values[:4], values[4:11], values, ("a.*", "a.*")), (False, True)):
            current = factory.one_of(*aliases, ignore_case=folded)
            prior = bt.filters.any_of(*(factory(alias, ignore_case=folded) for alias in aliases))
            for text, caption in product((*values, None, "other"), repeat=2):
                message = SimpleNamespace(text=text, caption=caption)
                self.assertEqual(current.matches(message), prior.matches(message))
                comparisons += 1
        self.assertEqual(comparisons, 8664)

    def test_limits_and_duplicates(self):
        class Derived(str):
            def casefold(self):
                raise AssertionError("subclasses must be excluded")
        for factory in FACTORIES:
            with self.assertRaises(ValueError):
                factory.one_of()
            with self.assertRaises(ValueError):
                factory.one_of(*(["a"] * 129))
            for invalid in (None, 1, Derived("a")):
                with self.assertRaises(TypeError):
                    factory.one_of(invalid)
            for invalid in ("a" * 4097, "\ud800"):
                with self.assertRaises(ValueError):
                    factory.one_of(invalid)
            with self.assertRaises(TypeError):
                factory.one_of("a", ignore_case=1)
            exact_max = "😀" * 4096
            exact = factory.one_of(*([exact_max] * 8))
            self.assertTrue(exact.matches(SimpleNamespace(text=exact_max, caption=exact_max)))
            with self.assertRaises(ValueError):
                factory.one_of(*([exact_max] * 8), "a")
            maximum_count = factory.one_of(*(["a"] * 128))
            self.assertTrue(maximum_count.matches(SimpleNamespace(text="a", caption="a")))
            for malformed in (None, 123, Derived("a"), "a" * 4097, "\ud800"):
                self.assertFalse(maximum_count.matches(SimpleNamespace(text=malformed, caption=malformed)))
            empty = factory.one_of("")
            self.assertFalse(empty.matches(SimpleNamespace(text=None, caption=None)))
            self.assertTrue(empty.matches(SimpleNamespace(text="", caption="")))
            folded = factory.one_of("STRASSE", "Straße", ignore_case=True)
            self.assertTrue(folded.matches(SimpleNamespace(text="straße", caption="straße")))
            self.assertFalse(folded.matches(SimpleNamespace(text=" straße", caption=" straße")))
        self.assertTrue(bt.filters.text_or_caption.one_of("Help").matches(
            SimpleNamespace(text="\ud800", caption="Help")))
        self.assertTrue(bt.filters.text_or_caption.one_of("Help").matches(
            SimpleNamespace(text="Help", caption="\ud800")))

    def test_literal_not_regex_or_normalized(self):
        choice = bt.filters.text.one_of("a.*", "ک", "é")
        for value in ("abc", "ك", "e\u0301", "a.* ", "A.*"):
            self.assertFalse(choice.matches(SimpleNamespace(text=value)))
        for value in ("a.*", "ک", "é"):
            self.assertTrue(choice.matches(SimpleNamespace(text=value)))


if __name__ == "__main__":
    unittest.main()
