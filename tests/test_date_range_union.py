"""Pure half-open union of synthetic Gregorian date windows."""
from dataclasses import FrozenInstanceError
import unittest

import batoon as bt
from test_offline_network import block_external_network


validate = bt.validate_date_range


class DateRangeUnionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_overlaps_touching_nested_and_disjoint_windows_sorted(self):
        first = validate("2027-02-01", "2027-02-04")
        second = validate("2027-02-03", "2027-02-06")
        touch = validate("2027-02-06", "2027-02-07")
        separate = validate("2027-02-09", "2027-02-10")
        nested = validate("2027-02-02", "2027-02-03")
        empty = validate("2027-02-08", "2027-02-08")
        ranges = [separate, second, empty, nested, first, touch, first]
        original = list(ranges)
        result = bt.merge_date_ranges(ranges)
        self.assertEqual(result, (
            validate("2027-02-01", "2027-02-07"),
            validate("2027-02-09", "2027-02-10"),
        ))
        self.assertEqual(sum(item.days for item in result), 7)
        self.assertEqual(ranges, original)
        self.assertIsNot(result[1], separate)
        ranges.clear()
        self.assertEqual(result[0].days, 6)
        with self.assertRaises(FrozenInstanceError):
            result[0].days = 10

    def test_granularity_leap_year_year_boundary_and_gregorian_endpoints(self):
        entries = [
            validate("2024-02-28", "2024-02-29"),
            validate("2024-02-29", "2024-03-01"),
            validate("2026-12-31", "2027-01-01"),
            validate("2027-01-01", "2027-01-02"),
            validate("0001-01-01", "0001-01-02"),
            validate("9999-12-30", "9999-12-31"),
        ]
        result = bt.merge_date_ranges(tuple(reversed(entries)))
        self.assertEqual(tuple((item.start, item.end, item.days) for item in result), (
            ("0001-01-01", "0001-01-02", 1),
            ("2024-02-28", "2024-03-01", 2),
            ("2026-12-31", "2027-01-02", 2),
            ("9999-12-30", "9999-12-31", 1),
        ))
        self.assertEqual(bt.merge_date_ranges([validate("۲۰۲۷-۰۱-۰۱", "۲۰۲۷-۰۱-۰۲")]),
                         (validate("2027-01-01", "2027-01-02"),))

    def test_empty_ranges_and_all_input_validation(self):
        empty = validate("2027-02-01", "2027-02-01")
        self.assertEqual(bt.merge_date_ranges([]), ())
        self.assertEqual(bt.merge_date_ranges(()), ())
        self.assertEqual(bt.merge_date_ranges([empty] * 128), ())
        for invalid in (
            validate("invalid", "2027-02-01"), validate("2027-02-02", "2027-02-01"),
            validate("2027-02-01", "2027-02-03", maximum_days=1),
        ):
            with self.assertRaises(ValueError):
                bt.merge_date_ranges([empty, invalid])
        with self.assertRaises(ValueError):
            bt.merge_date_ranges([empty] * 129)
        for invalid in ([empty, None], {"range": empty}, [("2027-02-01", "2027-02-02")]):
            with self.assertRaises(TypeError):
                bt.merge_date_ranges(invalid)

    def test_distinct_half_open_gap_not_merged_and_same_date_empty_does_not_bridge(self):
        a = validate("2027-02-01", "2027-02-02")
        b = validate("2027-02-03", "2027-02-04")
        empty = validate("2027-02-02", "2027-02-02")
        self.assertEqual(bt.merge_date_ranges([a, empty, b]), (a, b))
        self.assertEqual(bt.merge_date_ranges([a, validate("2027-02-02", "2027-02-03"), b]),
                         (validate("2027-02-01", "2027-02-04"),))
