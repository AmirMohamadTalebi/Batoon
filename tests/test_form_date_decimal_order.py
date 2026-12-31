"""Native date decimal checks preserve all digit scripts and group positions."""

from datetime import date
import unittest

import batoon as bt


class FormDateDecimalOrderTests(unittest.TestCase):
    def test_all_unicode_decimal_digits_at_each_date_position(self):
        field = bt.FormField.iso_date()
        template = "2024-02-29"
        positions = (0, 1, 2, 3, 5, 6, 8, 9)
        count = 0
        for cp in range(0x110000):
            char = chr(cp)
            if not char.isdecimal():
                continue
            for position in positions:
                raw = template[:position] + char + template[position + 1:]
                # Independent Gregorian validation accepts Python decimal
                # conversions of each group, not other Unicode number types.
                try:
                    expected = date(int(raw[:4]), int(raw[5:7]), int(raw[8:])).isoformat()
                except ValueError:
                    expected = None
                result = field.parse(raw)
                self.assertEqual(result.value, expected)
                self.assertEqual(result.reason, None if expected is not None else "invalid_date")
                count += 1
        self.assertGreater(count, 4000)

    def test_each_invalid_group_and_raw_error_precedence(self):
        field = bt.FormField.iso_date(minimum="۲۰۰۰-۰۱-۰۱", maximum="٢٠٩٩-١٢-٣١", trim=True)
        template = "2024-02-29"
        for cp in ("²", "Ⅳ", "+", " ", "−", "\u200c", "x"):
            for position in (0, 3, 5, 6, 8, 9):
                raw = template[:position] + cp + template[position + 1:]
                result = field.parse(raw)
                self.assertEqual((result.value, result.reason), (None, "invalid_date"))
        self.assertEqual(field.parse("٢٠٢٤-۰۲-٢٩").value, "2024-02-29")
        self.assertEqual(field.parse("1999-12-31").reason, "out_of_range")
        self.assertEqual(field.parse("2027-02-29").reason, "invalid_date")
        self.assertEqual(field.parse("2024-02-2\ud800").reason, "invalid_unicode")
        self.assertEqual(field.parse(" " * 4097).reason, "input_too_large")

    def test_schema_detached_rule_keeps_mixed_scripts_and_boundaries(self):
        field = bt.FormField.iso_date(minimum="2027-01-01", maximum="۲۰۲۷-۱۲-۳۱")
        schema = bt.FormSchema({"day": field})
        for value in ("۲۰۲۷-۰۱-۰۱", "2027-12-31", "٢٠٢٧-۰۵-٠٦"):
            self.assertTrue(schema.validate({"day": value}).ok)
        for value in ("2028-01-01", "2027-02-29", "2027-01-0²"):
            self.assertFalse(schema.validate({"day": value}).ok)
