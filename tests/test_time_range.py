"""Ordinary offline clock interval validation and reservation workflow."""

from dataclasses import FrozenInstanceError
import unittest

import batoon as bt


class TimeRangeTests(unittest.TestCase):
    def assert_valid(self, result, start, end, minutes, overnight=False):
        self.assertIs(type(result), bt.TimeRangeResult)
        self.assertTrue(result.ok)
        self.assertIsNone(result.reason)
        self.assertEqual((result.start, result.end, result.minutes, result.overnight),
                         (start, end, minutes, overnight))
        self.assertIs(type(result.minutes), int)
        self.assertIs(type(result.overnight), bool)

    def assert_invalid(self, result, reason):
        self.assertIs(type(result), bt.TimeRangeResult)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, reason)
        self.assertEqual((result.start, result.end, result.minutes, result.overnight),
                         (None, None, None, None))

    def test_unicode_canonical_and_explicit_overnight(self):
        for start, end, first, last, minutes, overnight in (
            ("۰۹:۰۰", "۱۱:۳۰", "09:00", "11:30", 150, False),
            ("٠٩:٠٠", "１２:３０", "09:00", "12:30", 210, False),
            ("0۹:٠०", "۱1:३0", "09:00", "11:30", 150, False),
            ("00:00", "23:59", "00:00", "23:59", 1439, False),
            ("22:00", "02:00", "22:00", "02:00", 240, True),
            ("23:59", "00:00", "23:59", "00:00", 1, True),
            ("00:01", "00:00", "00:01", "00:00", 1439, True),
            ("12:00", "12:00", "12:00", "12:00", 0, False),
        ):
            with self.subTest(start=start, end=end):
                self.assert_valid(bt.validate_time_range(start, end, allow_overnight=True),
                                  first, last, minutes, overnight)
                default = bt.validate_time_range(start, end)
                if overnight:
                    self.assert_invalid(default, "reversed")
                else:
                    self.assert_valid(default, first, last, minutes)

    def test_grammar_matches_nontrimming_existing_form_field(self):
        rule = bt.FormField.clock_time(trim=False)
        for raw in (None, True, 900, b"09:00", {}, [], "", "9:00", "09:0",
                    "09：00", "09.00", "09:00:00", "24:00", "23:60",
                    " 09:00", "09:00 ", "09:00Z", "09:00 AM", "²9:00",
                    "09:00+03:30", "09:00\n", "😀", "0\ud800:00",
                    " " * 4097, "synthetic-private-marker"):
            with self.subTest(raw_type=type(raw)):
                self.assertFalse(rule.parse(raw).ok)
                self.assert_invalid(bt.validate_time_range(raw, "12:00"), "invalid_start")
                self.assert_invalid(bt.validate_time_range("09:00", raw), "invalid_end")
        for raw in ("00:00", "23:59", "۰۹:۳۰", "١٧:٤٥", "１２:００", "0۹:٠०"):
            parsed = rule.parse(raw)
            self.assertTrue(parsed.ok)
            result = bt.validate_time_range(raw, raw)
            self.assert_valid(result, parsed.value, parsed.value, 0)

    def test_duration_bounds_and_reason_precedence(self):
        self.assert_valid(bt.validate_time_range("09:00", "11:30", minimum_minutes=150,
                                                 maximum_minutes=150),
                          "09:00", "11:30", 150)
        self.assert_valid(bt.validate_time_range("22:00", "02:00", minimum_minutes=240,
                                                 maximum_minutes=240, allow_overnight=True),
                          "22:00", "02:00", 240, True)
        self.assert_valid(bt.validate_time_range("12:00", "12:00", maximum_minutes=0,
                                                 allow_overnight=True), "12:00", "12:00", 0)
        for start, end, options, reason in (
            ("bad", "bad", {}, "invalid_start"),
            ("09:00", "bad", {"minimum_minutes": 5}, "invalid_end"),
            ("22:00", "02:00", {"minimum_minutes": 999}, "reversed"),
            ("22:00", "02:00", {"allow_overnight": True, "maximum_minutes": 239}, "out_of_range"),
            ("09:00", "11:30", {"minimum_minutes": 151}, "out_of_range"),
            ("09:00", "11:30", {"maximum_minutes": 149}, "out_of_range"),
            ("12:00", "12:00", {"minimum_minutes": 1, "allow_overnight": True}, "out_of_range"),
        ):
            self.assert_invalid(bt.validate_time_range(start, end, **options), reason)
        self.assert_valid(bt.validate_time_range("09:00", "11:30", maximum_minutes=10**80),
                          "09:00", "11:30", 150)
        self.assert_invalid(bt.validate_time_range("09:00", "11:30", minimum_minutes=10**80),
                            "out_of_range")

    def test_configuration_validation_before_inputs(self):
        for options in (
            {"minimum_minutes": None}, {"minimum_minutes": True},
            {"minimum_minutes": 1.0}, {"maximum_minutes": "30"},
            {"maximum_minutes": False}, {"allow_overnight": None},
            {"allow_overnight": 1}, {"allow_overnight": "yes"},
        ):
            with self.assertRaises(TypeError):
                bt.validate_time_range("bad", "bad", **options)
        for options in ({"minimum_minutes": -1}, {"maximum_minutes": -1},
                        {"minimum_minutes": 10, "maximum_minutes": 9}):
            with self.assertRaises(ValueError):
                bt.validate_time_range("bad", "bad", **options)
        with self.assertRaises(TypeError):
            bt.validate_time_range("09:00", "11:30", 150)

    def test_immutable_result_and_no_partial_values(self):
        result = bt.validate_time_range("22:00", "02:00", allow_overnight=True)
        for marker in ("22:00", "02:00", "240", "overnight"):
            self.assertNotIn(marker, repr(result))
        for name, value in (("start", "12:00"), ("end", "13:00"), ("minutes", 1),
                            ("overnight", False), ("reason", "reversed")):
            with self.assertRaises(FrozenInstanceError):
                setattr(result, name, value)
        with self.assertRaises(TypeError):
            bt.TimeRangeResult()
        self.assert_valid(result, "22:00", "02:00", 240, True)
        rejected = bt.validate_time_range("09:00", "bad")
        self.assert_invalid(rejected, "invalid_end")
        self.assertNotIn("09:00", repr(rejected))

    def test_booking_form_valid_individual_fields_need_explicit_range_rule(self):
        schema = bt.FormSchema({
            "start": bt.FormField.clock_time(),
            "end": bt.FormField.clock_time(),
        })
        raw = {"start": "۰۹:۰۰", "end": "۱۱:۳۰"}
        filled = schema.validate(raw)
        self.assertTrue(filled.ok)
        self.assertEqual(filled.values, {"start": "09:00", "end": "11:30"})
        booking = bt.validate_time_range(filled.values["start"], filled.values["end"],
                                         minimum_minutes=30, maximum_minutes=180)
        self.assert_valid(booking, "09:00", "11:30", 150)
        self.assertEqual(raw, {"start": "۰۹:۰۰", "end": "۱۱:۳۰"})
        short = schema.validate({"start": "09:00", "end": "09:15"})
        self.assertTrue(short.ok)
        self.assert_invalid(bt.validate_time_range(short.values["start"], short.values["end"],
                                                   minimum_minutes=30), "out_of_range")
        reversed_values = schema.validate({"start": "22:00", "end": "02:00"})
        self.assertTrue(reversed_values.ok)
        self.assert_invalid(bt.validate_time_range(**reversed_values.values), "reversed")
