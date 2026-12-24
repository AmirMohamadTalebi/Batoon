"""Deferred offline regression coverage for exact fixed-scale decimal input."""

from decimal import Decimal, localcontext
import unittest

import batoon as bt


class FormFixedDecimalTests(unittest.TestCase):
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

    def test_exact_unicode_decimal_grammar_and_canonical_fixed_scale(self):
        field = bt.FormField.fixed_decimal(scale=2, minimum="-1000", maximum="1000")
        for text, value in (
            ("0", "0.00"), ("-0", "0.00"), ("-۰.۰", "0.00"), ("+۰۰.۰۰", "0.00"),
            ("1", "1.00"), ("1.2", "1.20"), ("+001.02", "1.02"),
            ("+۰۰۱٢.٣۴", "12.34"), ("-٤٢.٥", "-42.50"), ("२.५", "2.50"),
            ("１２.３４", "12.34"), ("0.01", "0.01"), ("-0.01", "-0.01"),
            ("1000", "1000.00"), ("-1000.00", "-1000.00"),
        ):
            with self.subTest(text=text):
                self.assert_valid(field.parse(text), value)
        for text in ("1000.01", "-1000.01", "۹۹۹۹"):
            self.assert_invalid(field.parse(text), "out_of_range")
        one = bt.FormField.fixed_decimal(scale=1, minimum="-9", maximum="9")
        self.assert_valid(one.parse("2"), "2.0")
        self.assert_invalid(one.parse("2.00"), "invalid_decimal")
        six = bt.FormField.fixed_decimal(scale=6, minimum="-9", maximum="9")
        self.assert_valid(six.parse("1.234"), "1.234000")
        self.assert_valid(six.parse("-0.000000"), "0.000000")
        self.assert_invalid(six.parse("1.2345678"), "invalid_decimal")

    def test_no_rounding_exponents_grouping_or_other_decimal_sign_syntax(self):
        field = bt.FormField.fixed_decimal(scale=2, minimum="-1000", maximum="1000")
        for text in (
            "", "+", "-", ".5", "-.5", "1.", "1.234", "1.000", "1..2",
            "1,23", "1,234.00", "۱٬۲۳۴", "۱٫۲", "1_000", "1 2", "+ 1",
            "1e2", "1E2", "1e-1", "NaN", "Infinity", "0x10", "−1.2",
            "＋1.2", "－1.2", "1．2", "².1", "Ⅳ.2", "12\u200b",
            " 1.2", "1.2 ", "1.2\n",
        ):
            with self.subTest(text=text):
                self.assert_invalid(field.parse(text), "invalid_decimal")
        trimmed = bt.FormField.fixed_decimal(scale=2, minimum="-10", maximum="10", trim=True)
        self.assert_valid(trimmed.parse("\u2003\t-۰.۰\n"), "0.00")
        self.assert_valid(trimmed.parse(" 1.2 "), "1.20")
        self.assert_invalid(trimmed.parse(" 1.234 "), "invalid_decimal")
        self.assert_invalid(trimmed.parse("1 .2"), "invalid_decimal")
        with localcontext() as context:
            context.prec = 1
            self.assert_valid(trimmed.parse("1.23"), "1.23")
            self.assert_valid(trimmed.parse("9.99"), "9.99")
            self.assert_invalid(trimmed.parse("9.999"), "invalid_decimal")

    def test_inclusive_scaled_integer_bounds_and_canonical_padding(self):
        bounded = bt.FormField.fixed_decimal(scale=2, minimum="-۱.۲", maximum="1.25", trim=True)
        self.assert_valid(bounded.parse(" -1.20 "), "-1.20")
        self.assert_valid(bounded.parse("۱.۲۵"), "1.25")
        self.assert_invalid(bounded.parse("-1.21"), "out_of_range")
        self.assert_invalid(bounded.parse("1.26"), "out_of_range")
        self.assert_invalid(bounded.parse("1.250"), "invalid_decimal")
        zero = bt.FormField.fixed_decimal(scale=2, minimum="-0.0", maximum="+0")
        self.assert_valid(zero.parse("-۰۰.۰۰"), "0.00")
        self.assert_valid(zero.parse("0"), "0.00")
        self.assert_invalid(zero.parse("-0.01"), "out_of_range")
        singleton = bt.FormField.fixed_decimal(scale=2, minimum="01.2", maximum="1.20")
        self.assert_valid(singleton.parse("+001.20"), "1.20")
        self.assert_invalid(singleton.parse("1.21"), "out_of_range")

    def test_scaled_digit_cap_counts_leading_zeros_and_scale_padding(self):
        # 62 whole digits + 2 implied/padded fractional digits = 64.
        maximum = "9" * 62 + ".99"
        field = bt.FormField.fixed_decimal(scale=2, minimum="-" + maximum, maximum=maximum)
        self.assert_valid(field.parse(maximum), maximum)
        self.assert_valid(field.parse("-" + maximum), "-" + maximum)
        self.assert_valid(field.parse("9" * 62), "9" * 62 + ".00")
        self.assert_valid(field.parse("0" * 62), "0.00")
        self.assert_valid(field.parse("-" + "0" * 62 + ".00"), "0.00")
        for text in ("9" * 63, "0" * 63, "0" * 63 + ".0", "0" * 62 + ".000"):
            self.assert_invalid(field.parse(text), "invalid_decimal")
        max_six = "9" * 58 + ".999999"
        six = bt.FormField.fixed_decimal(scale=6, minimum="-" + max_six, maximum=max_six)
        self.assert_valid(six.parse(max_six), max_six)
        self.assert_valid(six.parse("0" * 58 + ".1"), "0.100000")
        self.assert_invalid(six.parse("0" * 59), "invalid_decimal")

    def test_invalid_configuration_type_grammar_scale_bounds_are_neutral(self):
        marker = "synthetic-private-decimal"

        class TextSubclass(str):
            def strip(self):
                raise AssertionError("Nonplain bounds must not execute hooks")

        class IntSubclass(int):
            pass

        defaults = {"scale": 2, "minimum": "-1", "maximum": "1"}
        for override in (
            {"scale": True}, {"scale": 0}, {"scale": 7}, {"scale": 1.0}, {"scale": "2"},
            {"scale": IntSubclass(2)}, {"minimum": None}, {"maximum": 3},
            {"minimum": Decimal("0")}, {"maximum": TextSubclass("1")},
            {"trim": None}, {"trim": 1}, {"trim": marker},
            {"minimum": marker}, {"maximum": marker + "\ud800"},
            {"minimum": "-.1"}, {"maximum": "1."}, {"minimum": "-1.234"},
            {"maximum": "1e3"}, {"minimum": " -1", "trim": True},
            {"maximum": "1 ", "trim": True}, {"minimum": "1.01"}, {"maximum": "-1.01"},
            {"minimum": "-" + "0" * 63}, {"maximum": "9" * 63},
            {"minimum": "x" * 4097},
        ):
            with self.subTest(options=tuple(override)):
                with self.assertRaises((TypeError, ValueError)) as caught:
                    bt.FormField.fixed_decimal(**(defaults | override))
                self.assertNotIn(marker, str(caught.exception))
                self.assertIsNone(caught.exception.__context__)
        with self.assertRaises(TypeError):
            bt.FormField.fixed_decimal(scale=2, minimum="-1")
        with self.assertRaises(TypeError):
            bt.FormField.fixed_decimal(scale=2, maximum="1")
        with self.assertRaises(TypeError):
            bt.FormField.fixed_decimal(2, "-1", "1")

    def test_existing_raw_input_caps_and_no_private_value_in_repr(self):
        marker = "synthetic-private-decimal"
        field = bt.FormField.fixed_decimal(scale=2, minimum="-10", maximum="10", trim=True)

        class TextSubclass(str):
            def strip(self):
                raise AssertionError("Nonplain input must not invoke hooks")

        self.assert_invalid(field.parse(None), "missing")
        for value in (False, 3, 1.25, Decimal("1.25"), b"1.25", [], {}, TextSubclass("1.25")):
            self.assert_invalid(field.parse(value), "not_text")
        for text in (marker + "\ud800", "\udfff"):
            result = field.parse(text)
            self.assert_invalid(result, "invalid_unicode")
            self.assertNotIn(marker, repr(result))
        result = field.parse(marker)
        self.assert_invalid(result, "invalid_decimal")
        self.assertNotIn(marker, repr(result))
        self.assert_valid(field.parse(" " * 4092 + "1.25"), "1.25")
        self.assert_invalid(field.parse(" " * 4093 + "1.25"), "input_too_large")
        self.assert_invalid(field.parse("😀" * 4096), "invalid_decimal")
        self.assert_invalid(field.parse("😀" * 4097), "input_too_large")
        self.assertNotIn("1.25", repr(field.parse("1.25")))

    def test_form_schema_detaches_scaled_rules_and_rejects_malformed_internal_flags(self):
        original = bt.FormField.fixed_decimal(scale=2, minimum="-1", maximum="1.25")
        fields = {
            "decimal": original,
            "quantity": bt.FormField.integer(minimum=0, maximum=9),
            "day": bt.FormField.iso_date(),
            "item": bt.FormField.choice(("كيك",), persian_letters=True),
        }
        schema = bt.FormSchema(fields)
        fields["decimal"] = bt.FormField.text()
        object.__setattr__(original, "_scale", 1)
        raw = {"decimal": "۱.۲۵", "quantity": "۲", "day": "۲۰۲۴-۰۲-۲۹", "item": "کیک"}
        result = schema.validate(raw)
        self.assertTrue(result.ok)
        self.assertEqual(result.values, {"decimal": "1.25", "quantity": 2,
                                         "day": "2024-02-29", "item": "كيك"})
        for value, reason in (("1.26", "out_of_range"), ("1.250", "invalid_decimal"), (None, "missing")):
            invalid = schema.validate({**raw, "decimal": value})
            self.assertFalse(invalid.ok)
            self.assertEqual(invalid.invalid_keys, ("decimal",))
            self.assert_invalid(invalid.results["decimal"], reason)
            with self.assertRaises(ValueError):
                invalid.values

        for attribute, bad in (
            ("_scale", 0), ("_scale", 7), ("_scale", True), ("_scale", "2"),
            ("_minimum", True), ("_maximum", False), ("_maximum", 10**64),
            ("_minimum", -(10**64)), ("_minimum", 126),  # Above maximum scaled value 125.
            ("_choices", ("x",)), ("_persian_letters", True),
        ):
            forged = bt.FormField.fixed_decimal(scale=2, minimum="-1", maximum="1.25")
            object.__setattr__(forged, attribute, bad)
            with self.assertRaises((TypeError, ValueError)):
                bt.FormSchema({"decimal": forged})
        for other in (bt.FormField.text(), bt.FormField.integer(minimum=0, maximum=9),
                      bt.FormField.choice(("yes",)), bt.FormField.iso_date()):
            object.__setattr__(other, "_scale", 2)
            with self.assertRaises((TypeError, ValueError)):
                bt.FormSchema({"other": other})

    def test_existing_rules_keep_distinct_validation_behavior(self):
        self.assert_valid(bt.FormField.text().parse("۱.۲"), "۱.۲")
        self.assert_valid(bt.FormField.choice(("۱.۲",)).parse("۱.۲"), "۱.۲")
        self.assert_invalid(bt.FormField.choice(("۱.۲",)).parse("1.2"), "not_a_choice")
        self.assert_valid(bt.FormField.choice(("كيك",), persian_letters=True).parse("کیک"), "كيك")
        self.assert_invalid(bt.FormField.integer(minimum=0, maximum=100).parse("1.2"), "invalid_integer")
        self.assert_valid(bt.FormField.iso_date().parse("۲۰۲۴-۰۲-۲۹"), "2024-02-29")
