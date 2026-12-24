"""Deferred offline regression coverage for opt-in choice letter equivalence."""

import unittest
from unittest.mock import AsyncMock

import batoon as bt


class FormChoicePersianLettersTests(unittest.TestCase):
    def assert_valid(self, result, value):
        self.assertIsInstance(result, bt.FormResult)
        self.assertTrue(result.ok)
        self.assertIsNone(result.reason)
        self.assertIs(type(result.value), str)
        self.assertEqual(result.value, value)

    def assert_invalid(self, result, reason):
        self.assertIsInstance(result, bt.FormResult)
        self.assertFalse(result.ok)
        self.assertIsNone(result.value)
        self.assertEqual(result.reason, reason)

    def test_exact_default_unchanged_and_opt_in_preserves_configured_spelling(self):
        for exact in (
            bt.FormField.choice(("كيك", "کیک")),
            bt.FormField.choice(("كيك", "کیک"), persian_letters=False),
        ):
            self.assert_valid(exact.parse("كيك"), "كيك")
            self.assert_valid(exact.parse("کیک"), "کیک")
            self.assert_invalid(exact.parse("کيك"), "not_a_choice")

        arabic = bt.FormField.choice(("كيك", "كتاب", ""), persian_letters=True)
        for actual, expected in (
            ("کیک", "كيك"), ("کيك", "كيك"), ("كيك", "كيك"),
            ("کتاب", "كتاب"), ("كتاب", "كتاب"), ("", ""),
        ):
            self.assert_valid(arabic.parse(actual), expected)
        persian = bt.FormField.choice(("کیک", "کتاب"), persian_letters=True)
        self.assert_valid(persian.parse("كيك"), "کیک")
        self.assert_valid(persian.parse("كتاب"), "کتاب")

    def test_only_two_letters_no_fuzzy_case_accent_digit_or_whitespace_equivalence(self):
        field = bt.FormField.choice(("کیک", "yes", "می\u200cروم", "عدد ۱۲", "ة", "ى", "أ"), persian_letters=True)
        for text, value in (("كيك", "کیک"), ("مي\u200cروم", "می\u200cروم"),
                            ("yes", "yes"), ("عدد ۱۲", "عدد ۱۲"), ("ة", "ة"), ("ى", "ى"), ("أ", "أ")):
            self.assert_valid(field.parse(text), value)
        for text in (
            "کىک", "کِیک", "کیک ", " کیک", "کي\u200cك",
            "YES", "Yes", "میروم", "می روم", "مي\u200bروم",
            "عدد ١٢", "عدد 12", "ه", "هٔ", "ی", "ي", "ا",
        ):
            with self.subTest(text=text):
                self.assert_invalid(field.parse(text), "not_a_choice")
        # A third, similar Arabic character is distinct, not a fold collision.
        distinct = bt.FormField.choice(("ی", "ى"), persian_letters=True)
        self.assert_valid(distinct.parse("ي"), "ی")
        self.assert_valid(distinct.parse("ى"), "ى")

    def test_trim_still_explicit_empty_choice_and_raw_lengths(self):
        trimmed = bt.FormField.choice(("كيك", ""), trim=True, persian_letters=True)
        self.assert_valid(trimmed.parse("\u2003\tکیک\n"), "كيك")
        self.assert_valid(trimmed.parse(" \t "), "")
        self.assert_invalid(trimmed.parse("کی ک"), "not_a_choice")
        untrimmed = bt.FormField.choice((" كيك ", ""), persian_letters=True)
        self.assert_valid(untrimmed.parse(" کیک "), " كيك ")
        self.assert_invalid(untrimmed.parse("کیک"), "not_a_choice")
        self.assert_invalid(untrimmed.parse(" "), "not_a_choice")
        self.assert_valid(trimmed.parse(" " * 4093 + "کیک"), "كيك")
        self.assert_invalid(trimmed.parse(" " * 4094 + "کیک"), "input_too_large")
        long_choice = "ي" * 4096
        long_rule = bt.FormField.choice((long_choice,), persian_letters=True)
        self.assert_valid(long_rule.parse("ی" * 4096), long_choice)
        self.assert_invalid(long_rule.parse("ی" * 4097), "input_too_large")

    def test_equivalent_collisions_and_invalid_options_are_neutral_configuration_errors(self):
        marker = "synthetic-private-choice"
        for choices in (
            ("کی" + marker, "كي" + marker),
            ("کیک", "كيك"),
            ("ی", "ي"),
            ("ک", "ك"),
            ("yes", "yes"),
            ("", ""),
        ):
            with self.assertRaises(ValueError) as caught:
                bt.FormField.choice(choices, persian_letters=True)
            self.assertNotIn(marker, str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
        with self.assertRaises(ValueError):
            bt.FormField.choice((" كيك ",), trim=True, persian_letters=True)

        for bad in (None, 0, 1, "true", marker, object()):
            with self.assertRaises(TypeError) as caught:
                bt.FormField.choice(("کی",), persian_letters=bad)
            self.assertNotIn(marker, str(caught.exception))
        for choices in (
            [], [marker + "\ud800"], ["x" * 4097],
            [str(index) for index in range(129)],
            [chr(0x1F600 + index) + "😀" * 4095 for index in range(33)],
        ):
            with self.assertRaises(ValueError) as caught:
                bt.FormField.choice(choices, persian_letters=True)
            self.assertNotIn(marker, str(caught.exception))
            self.assertIsNone(caught.exception.__context__)

    def test_malformed_input_and_private_text_unchanged(self):
        marker = "synthetic-private-choice"

        class TextSubclass(str):
            def strip(self):
                raise AssertionError("Nonplain raw text must not invoke hooks")

        field = bt.FormField.choice(("كيك",), persian_letters=True, trim=True)
        self.assert_invalid(field.parse(None), "missing")
        for value in (False, 3, b"abc", [], {}, TextSubclass("کیک")):
            self.assert_invalid(field.parse(value), "not_text")
        for text in (marker + "\ud800", "\udfff"):
            result = field.parse(text)
            self.assert_invalid(result, "invalid_unicode")
            self.assertNotIn(marker, repr(result))

        bot = AsyncMock(spec=bt.Bot)
        message = bt.Message(7, bt.Chat(42, "private"), "کیک", {}, bot)
        parsed = field.parse(message.text)
        self.assert_valid(parsed, "كيك")
        self.assertEqual(message.text, "کیک")
        self.assertNotIn("كيك", repr(parsed))
        self.assertTrue(bt.filters.persian_text("كيك").matches(message))
        self.assertFalse(bt.filters.text("كيك").matches(message))
        self.assertFalse(bt.filters.persian_text("کىک").matches(message))
        self.assertFalse(bot.mock_calls)

    def test_form_schema_detaches_equivalence_flag_and_canonical_configured_choices(self):
        configured_choices = ["كيك", "كتاب"]
        folded = bt.FormField.choice(configured_choices, persian_letters=True)
        exact = bt.FormField.choice(("کی",))
        fields = {"folded": folded, "exact": exact, "day": bt.FormField.iso_date()}
        schema = bt.FormSchema(fields)
        configured_choices[0] = "changed"
        fields["folded"] = bt.FormField.text()
        object.__setattr__(folded, "_persian_letters", False)
        result = schema.validate({"day": "۲۰۲۴-۰۲-۲۹", "exact": "کی", "folded": "کیک"})
        self.assertTrue(result.ok)
        self.assertEqual(result.values, {"folded": "كيك", "exact": "کی", "day": "2024-02-29"})
        rejected = schema.validate({"day": "2024-02-29", "exact": "كي", "folded": "کتاب"})
        self.assertFalse(rejected.ok)
        self.assertEqual(rejected.invalid_keys, ("exact",))
        self.assert_valid(rejected.results["folded"], "كتاب")
        self.assert_invalid(rejected.results["exact"], "not_a_choice")
        with self.assertRaises(ValueError):
            rejected.values

        for forged, bad in (
            (bt.FormField.choice(("کی",)), 1),
            (bt.FormField.choice(("کی",)), "true"),
            (bt.FormField.text(), True),
            (bt.FormField.integer(minimum=0, maximum=9), True),
            (bt.FormField.iso_date(), True),
        ):
            object.__setattr__(forged, "_persian_letters", bad)
            with self.assertRaises((TypeError, ValueError)):
                bt.FormSchema({"field": forged})
        collision = bt.FormField.choice(("کی", "كي"))
        object.__setattr__(collision, "_persian_letters", True)
        with self.assertRaises(ValueError):
            bt.FormSchema({"field": collision})
