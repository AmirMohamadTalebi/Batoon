"""Deferred offline acceptance fixtures for explicit Gregorian elapsed ranges."""

from dataclasses import FrozenInstanceError
from datetime import date
import unittest
from unittest.mock import patch

import batoon as bt


class DateRangeTests(unittest.TestCase):
    def assert_valid(self, result, start, end, days):
        self.assertIs(type(result), bt.DateRangeResult)
        self.assertTrue(result.ok)
        self.assertIsNone(result.reason)
        self.assertEqual((result.start, result.end, result.days), (start, end, days))
        self.assertIs(type(result.start), str)
        self.assertIs(type(result.end), str)
        self.assertIs(type(result.days), int)

    def assert_invalid(self, result, reason):
        self.assertIs(type(result), bt.DateRangeResult)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, reason)
        self.assertEqual((result.start, result.end, result.days), (None, None, None))

    def test_elapsed_gregorian_days_same_date_zero_and_canonical_endpoints(self):
        for start, end, canonical_start, canonical_end, days in (
            ("۲۰۲۴-۰۲-۲۹", "2۰٢4-०२-٢۹", "2024-02-29", "2024-02-29", 0),
            ("۲۰۲۴-۰۲-۲۸", "٢٠٢٤-٠٣-٠١", "2024-02-28", "2024-03-01", 2),
            ("2023-02-28", "2023-03-01", "2023-02-28", "2023-03-01", 1),
            ("1900-02-28", "1900-03-01", "1900-02-28", "1900-03-01", 1),
            ("2000-02-28", "2000-03-01", "2000-02-28", "2000-03-01", 2),
            ("2023-12-31", "2024-01-01", "2023-12-31", "2024-01-01", 1),
            ("1582-10-04", "1582-10-15", "1582-10-04", "1582-10-15", 11),
            ("۱۴۰۳-۰۱-۰۱", "۱۴۰۳-۰۱-۰۲", "1403-01-01", "1403-01-02", 1),
            ("0001-01-01", "9999-12-31", "0001-01-01", "9999-12-31", 3652058),
        ):
            with self.subTest(start=start, end=end):
                self.assert_valid(bt.validate_date_range(start, end), canonical_start, canonical_end, days)

    def test_exact_iso_input_no_trim_date_guess_or_time_conversion(self):
        marker = "synthetic-private-date-range"

        class TextSubclass(str):
            def encode(self, *args, **kwargs):
                raise AssertionError("Nonplain input must not invoke hooks")

        for bad in (
            None, True, 20240101, date(2024, 1, 1), b"2024-01-01",
            TextSubclass("2024-01-01"), {}, [], "",
            "2024-1-01", "2024-01-1", "2024/01/01", "2024−01−01",
            " 2024-01-01", "2024-01-01\n", "2024-01-01T00:00:00",
            "2024-01-01Z", "2024-01-01+03:30", "0000-01-01",
            "2023-02-29", "2024-04-31", "2024-13-01",
            marker + "\ud800", marker + "\udfff", " " * 4097, "😀" * 4097,
        ):
            with self.subTest(bad_type=type(bad)):
                first = bt.validate_date_range(bad, "2024-12-31")
                self.assert_invalid(first, "invalid_start")
                second = bt.validate_date_range("2024-01-01", bad)
                self.assert_invalid(second, "invalid_end")
                self.assertNotIn(marker, repr(first))
                self.assertNotIn(marker, repr(second))
        self.assert_valid(bt.validate_date_range("２０２４-０１-０１", "２０２４-０１-０２"),
                          "2024-01-01", "2024-01-02", 1)

    def test_failure_priority_start_then_end_then_order_then_range_without_partial_values(self):
        self.assert_invalid(bt.validate_date_range("bad", "also bad"), "invalid_start")
        self.assert_invalid(bt.validate_date_range("2024-01-01", "bad"), "invalid_end")
        self.assert_invalid(bt.validate_date_range("2024-03-01", "2024-02-29",
                                                   minimum_days=7, maximum_days=7), "reversed")
        self.assert_invalid(bt.validate_date_range("2024-02-29", "2024-03-01",
                                                   minimum_days=2), "out_of_range")
        self.assert_invalid(bt.validate_date_range("2024-02-29", "2024-03-01",
                                                   maximum_days=0), "out_of_range")
        result = bt.validate_date_range("2024-03-01", "2024-02-29")
        self.assertNotIn("2024-03-01", repr(result))
        self.assertNotIn("2024-02-29", repr(result))

    def test_inclusive_caller_budgets_zero_and_arbitrary_nonnegative_values(self):
        self.assert_valid(bt.validate_date_range("2024-02-29", "2024-02-29",
                                                 minimum_days=0, maximum_days=0),
                          "2024-02-29", "2024-02-29", 0)
        self.assert_valid(bt.validate_date_range("2024-02-29", "2024-03-01",
                                                 minimum_days=1, maximum_days=1),
                          "2024-02-29", "2024-03-01", 1)
        self.assert_valid(bt.validate_date_range("2024-02-28", "2024-03-01",
                                                 minimum_days=1, maximum_days=2),
                          "2024-02-28", "2024-03-01", 2)
        self.assert_invalid(bt.validate_date_range("2024-02-29", "2024-02-29",
                                                   minimum_days=1), "out_of_range")
        self.assert_valid(bt.validate_date_range("0001-01-01", "9999-12-31",
                                                 maximum_days=10**80),
                          "0001-01-01", "9999-12-31", 3652058)
        self.assert_invalid(bt.validate_date_range("0001-01-01", "9999-12-31",
                                                   minimum_days=10**80), "out_of_range")

    def test_invalid_budget_configuration_raises_before_endpoints_and_is_neutral(self):
        marker = "synthetic-private-date-range"

        class IntSubclass(int):
            pass

        for name in ("minimum_days", "maximum_days"):
            for bad in (True, False, 1.0, marker, IntSubclass(1), object()):
                with self.assertRaises(TypeError) as caught:
                    bt.validate_date_range(marker, marker, **{name: bad})
                self.assertNotIn(marker, str(caught.exception))
            for bad in (-1, -(10**80)):
                with self.assertRaises(ValueError) as caught:
                    bt.validate_date_range("invalid", "invalid", **{name: bad})
                self.assertNotIn(marker, str(caught.exception))
                self.assertIsNone(caught.exception.__context__)
        with self.assertRaises(TypeError):
            bt.validate_date_range("invalid", "invalid", minimum_days=None)
        with self.assertRaises(ValueError):
            bt.validate_date_range("invalid", "invalid", minimum_days=2, maximum_days=1)
        with self.assertRaises(ValueError):
            bt.validate_date_range("invalid", "invalid", minimum_days=10**80, maximum_days=0)
        with self.assertRaises(TypeError):
            bt.validate_date_range("2024-01-01", "2024-01-02", 1, 2)

    def test_result_immutable_private_and_no_io_or_implicit_cross_field_validation(self):
        with patch("builtins.open", side_effect=AssertionError("date range must not open files")), \
                patch("os.system", side_effect=AssertionError("date range must not run a shell")):
            result = bt.validate_date_range("0001-01-01", "9999-12-31")
        self.assert_valid(result, "0001-01-01", "9999-12-31", 3652058)
        for marker in ("0001-01-01", "9999-12-31", "3652058"):
            self.assertNotIn(marker, repr(result))
        for attr, value in (("start", "2024-01-01"), ("end", "2024-01-02"),
                            ("days", 1), ("reason", "reversed")):
            with self.assertRaises(FrozenInstanceError):
                setattr(result, attr, value)
        with self.assertRaises(TypeError):
            bt.DateRangeResult()
        with self.assertRaises(TypeError):
            result.__init__()
        self.assert_valid(result, "0001-01-01", "9999-12-31", 3652058)

        schema = bt.FormSchema({"start": bt.FormField.iso_date(), "end": bt.FormField.iso_date()})
        raw = {"start": "۲۰۲۴-۰۳-۰۱", "end": "۲۰۲۴-۰۲-۲۹"}
        supplied = schema.validate(raw)
        self.assertTrue(supplied.ok)  # Independent fields do not enforce a cross-field rule.
        values = supplied.values
        rejected = bt.validate_date_range(values["start"], values["end"])
        self.assert_invalid(rejected, "reversed")
        self.assertEqual(raw, {"start": "۲۰۲۴-۰۳-۰۱", "end": "۲۰۲۴-۰۲-۲۹"})
        self.assertEqual(supplied.values, {"start": "2024-03-01", "end": "2024-02-29"})
        accepted = bt.validate_date_range(values["end"], values["start"], maximum_days=1)
        self.assert_valid(accepted, "2024-02-29", "2024-03-01", 1)
