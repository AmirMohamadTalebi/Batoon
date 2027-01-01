"""Synthetic Gregorian union parity and detached results after validated merge."""
from datetime import date, timedelta
import random
import unittest

from batoon import DateRangeResult, merge_date_ranges, validate_date_range


def reference(ranges):
    pairs = []
    for interval in ranges:
        checked = validate_date_range(interval.start, interval.end)
        if not checked.ok or checked.start != interval.start or checked.end != interval.end or checked.days != interval.days:
            raise ValueError("Date range union requires accepted date ranges with canonical dates and days.")
        if interval.days > 0:
            pairs.append((interval.start, interval.end))
    pairs.sort()
    merged = []
    for start, end in pairs:
        if merged and start <= merged[-1][1]:
            previous_start, previous_end = merged[-1]
            if end > previous_end:
                merged[-1] = previous_start, end
        else:
            merged.append((start, end))
    return tuple(validate_date_range(start, end) for start, end in merged)


class DateRangeUnionReuseTests(unittest.TestCase):
    def test_ordinary_synthetic_sets_exact_reference_and_fresh_results(self):
        rng = random.Random(473)
        for base in (date(1, 1, 1), date(2024, 1, 1), date(9999, 1, 1)):
            for count in (0, 1, 3, 20, 128):
                for max_days in (0, 1, 5, 15):
                    intervals = []
                    for _ in range(count):
                        start = base + timedelta(days=rng.randrange(300))
                        end = start + timedelta(days=rng.randrange(max_days + 1))
                        intervals.append(validate_date_range(start.isoformat(), end.isoformat()))
                    expected = reference(intervals)
                    actual = merge_date_ranges(intervals)
                    self.assertEqual(actual, expected)
                    for result in actual:
                        self.assertIs(type(result), DateRangeResult)
                        for original in intervals:
                            self.assertIsNot(result, original)
        whole = validate_date_range("0001-01-01", "9999-12-31")
        self.assertEqual(merge_date_ranges([whole]), (whole,))
        self.assertIsNot(merge_date_ranges([whole])[0], whole)

    def test_inconsistent_date_values_keep_generic_error(self):
        message = "Date range union requires accepted date ranges with canonical dates and days."
        for field, value in (
            ("start", "2024-2-01"), ("start", "۲۰۲۴-۰۲-۰۱"),
            ("end", "2024-02-30"), ("end", "2024-01-31"),
            ("days", 8), ("days", True), ("reason", "invalid_start"),
        ):
            interval = validate_date_range("2024-02-01", "2024-02-02")
            object.__setattr__(interval, field, value)
            for ranges in ((interval,), (validate_date_range("2024-01-01", "2024-01-01"), interval)):
                with self.assertRaises(ValueError) as caught:
                    merge_date_ranges(ranges)
                self.assertEqual(str(caught.exception), message)
        uninitialized = object.__new__(DateRangeResult)
        with self.assertRaisesRegex(ValueError, "initialized accepted date ranges"):
            merge_date_ranges((uninitialized,))


if __name__ == "__main__":
    unittest.main()
