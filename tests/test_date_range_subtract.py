"""Pure caller-defined Gregorian date interval difference."""
from datetime import date
import unittest
import batoon as bt


def interval(start, end):
    return bt.validate_date_range(start, end)


def payload(ranges):
    return tuple((r.start, r.end, r.days, r.reason) for r in ranges)


class DateRangeSubtractTests(unittest.TestCase):
    def test_practical_split_and_untouched_original(self):
        source = [interval("2027-01-01", "2027-01-10")]
        excluded = [interval("2027-01-03", "2027-01-05")]
        before = payload(source), payload(excluded)
        output = bt.subtract_date_ranges(source, excluded)
        self.assertEqual(payload(output), (
            ("2027-01-01", "2027-01-03", 2, None),
            ("2027-01-05", "2027-01-10", 5, None),
        ))
        self.assertEqual((payload(source), payload(excluded)), before)
        unchanged = bt.subtract_date_ranges(source, ())
        self.assertEqual(payload(unchanged), payload(source))
        self.assertIsNot(unchanged[0], source[0])

    def test_overlap_spans_separate_base_touching_and_duplicates(self):
        source = [
            interval("2027-01-08", "2027-01-12"),
            interval("2027-01-01", "2027-01-05"),
            interval("2027-01-03", "2027-01-04"),
            interval("2027-01-12", "2027-01-12"),
            interval("2027-01-15", "2027-01-19"),
        ]
        excluded = [
            interval("2027-01-03", "2027-01-10"),
            interval("2027-01-04", "2027-01-11"),
            interval("2027-01-03", "2027-01-10"),
            interval("2027-01-11", "2027-01-11"),
            interval("2027-01-12", "2027-01-15"),
            interval("2027-01-17", "2027-01-25"),
        ]
        self.assertEqual(payload(bt.subtract_date_ranges(source, excluded)), (
            ("2027-01-01", "2027-01-03", 2, None),
            ("2027-01-11", "2027-01-12", 1, None),
            ("2027-01-15", "2027-01-17", 2, None),
        ))
        self.assertEqual(bt.subtract_date_ranges(source, [interval("2027-01-01", "2027-01-30")]), ())

    def test_bitmap_reference_all_small_masks(self):
        start = date(2027, 1, 1).toordinal()
        def day(i):
            return date.fromordinal(start + i).isoformat()
        masks = []
        for mask in range(64):
            # Unmerged one-day ranges in reverse order; independent set oracle.
            days = {i for i in range(6) if mask & (1 << i)}
            ranges = tuple(interval(day(i), day(i + 1)) for i in sorted(days, reverse=True))
            masks.append((days, ranges))
        for left, base in masks:
            for right, excluded in masks:
                expected = left - right
                got = bt.subtract_date_ranges(base, excluded)
                actual = set()
                previous_end = None
                for item in got:
                    a = date.fromisoformat(item.start).toordinal() - start
                    b = date.fromisoformat(item.end).toordinal() - start
                    self.assertLess(a, b)
                    self.assertEqual(item.days, b - a)
                    self.assertTrue(item.ok)
                    if previous_end is not None:
                        self.assertLess(previous_end, a)
                    previous_end = b
                    actual.update(range(a, b))
                self.assertEqual(actual, expected)

    def test_date_bounds_and_leap_day(self):
        source = (interval("0001-01-01", "9999-12-31"),)
        excluded = (interval("0001-01-01", "0001-01-02"),
                    interval("9999-12-30", "9999-12-31"))
        out = bt.subtract_date_ranges(source, excluded)
        self.assertEqual(payload(out), payload((interval("0001-01-02", "9999-12-30"),)))
        self.assertEqual(payload(bt.subtract_date_ranges(
            (interval("2028-02-28", "2028-03-02"),),
            (interval("2028-02-29", "2028-03-01"),))),
            (("2028-02-28", "2028-02-29", 1, None), ("2028-03-01", "2028-03-02", 1, None)))

    def test_both_sides_validated_even_if_other_empty(self):
        rejected = interval("bad", "2027-01-01")
        for invalid, error in [([rejected], ValueError), ([None], TypeError),
                               ({}, TypeError), ([interval("2027-01-01", "2027-01-02")] * 129, ValueError)]:
            with self.subTest(error=error):
                with self.assertRaises(error):
                    bt.subtract_date_ranges((), invalid)
                with self.assertRaises(error):
                    bt.subtract_date_ranges(invalid, ())
        self.assertEqual(bt.subtract_date_ranges((), ()), ())

    def test_256_output_bound(self):
        start = date(2030, 1, 1).toordinal()
        def day(i):
            return date.fromordinal(start + i).isoformat()
        # One long base range with 128 separate cuts; 127 independent base ranges.
        source = [interval(day(0), day(257))]
        source.extend(interval(day(259 + 2 * i), day(260 + 2 * i)) for i in range(127))
        excluded = [interval(day(1 + 2 * i), day(2 + 2 * i)) for i in range(128)]
        result = bt.subtract_date_ranges(source, excluded)
        self.assertEqual(len(result), 256)
        self.assertTrue(all(x.ok and x.days == 1 for x in result))
