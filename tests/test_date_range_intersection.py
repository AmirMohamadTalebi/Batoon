"""Synthetic local nominal Gregorian date-set intersection."""
from datetime import date, timedelta
import random
import unittest

import batoon as bt


validate = bt.validate_date_range
intersect = bt.intersect_date_ranges


def day_reference(first, second):
    """Independent small day-set oracle, not the interval merge algorithm."""
    def days(ranges):
        result = set()
        for interval in ranges:
            begin = date.fromisoformat(interval.start).toordinal()
            end = date.fromisoformat(interval.end).toordinal()
            result.update(range(begin, end))
        return result
    common = sorted(days(first) & days(second))
    expected = []
    if common:
        begin = previous = common[0]
        for ordinal in common[1:]:
            if ordinal != previous + 1:
                expected.append((date.fromordinal(begin).isoformat(),
                                 date.fromordinal(previous + 1).isoformat(), previous + 1 - begin))
                begin = ordinal
            previous = ordinal
        expected.append((date.fromordinal(begin).isoformat(),
                         date.fromordinal(previous + 1).isoformat(), previous + 1 - begin))
    return tuple(expected)


def values(ranges):
    return tuple((item.start, item.end, item.days) for item in ranges)


class DateRangeIntersectionTests(unittest.TestCase):
    def test_nominal_report_windows_and_fresh_results(self):
        first = [
            validate("2030-01-08", "2030-01-12"),
            validate("2030-01-01", "2030-01-05"),
            validate("2030-01-03", "2030-01-05"),
        ]
        second = [
            validate("2030-01-10", "2030-01-15"),
            validate("2030-01-03", "2030-01-09"),
            validate("2030-01-03", "2030-01-09"),
        ]
        original_first, original_second = first[:], second[:]
        result = intersect(first, second)
        self.assertEqual(values(result), (
            ("2030-01-03", "2030-01-05", 2),
            ("2030-01-08", "2030-01-09", 1),
            ("2030-01-10", "2030-01-12", 2),
        ))
        self.assertEqual(sum(item.days for item in result), 5)
        self.assertEqual(first, original_first)
        self.assertEqual(second, original_second)
        self.assertEqual(intersect(second, first), result)
        for item in result:
            self.assertIs(type(item), bt.DateRangeResult)
            self.assertTrue(item.ok)
            for source in original_first + original_second:
                self.assertIsNot(item, source)
        first.clear()
        second.clear()
        self.assertEqual(len(result), 3)

    def test_synthetic_day_reference_across_empty_overlap_and_touching_sets(self):
        rng = random.Random(479)
        base = date(2030, 1, 1)
        for _ in range(240):
            sides = []
            for _ in range(2):
                intervals = []
                for _ in range(rng.randrange(21)):
                    start = base + timedelta(days=rng.randrange(40))
                    end = start + timedelta(days=rng.randrange(9))
                    intervals.append(validate(start.isoformat(), end.isoformat()))
                sides.append(intervals)
            first, second = sides
            expected = day_reference(first, second)
            self.assertEqual(values(intersect(first, second)), expected)
            self.assertEqual(values(intersect(tuple(second), tuple(first))), expected)
        a = validate("2030-01-01", "2030-01-02")
        b = validate("2030-01-02", "2030-01-03")
        z = validate("2030-01-02", "2030-01-02")
        self.assertEqual(intersect([a], [b]), ())
        self.assertEqual(intersect([a], [z]), ())
        self.assertEqual(intersect([a], []), ())
        self.assertEqual(intersect([], [a]), ())
        self.assertEqual(intersect([], []), ())
        self.assertEqual(intersect([a], [a]), (a,))
        self.assertIsNot(intersect([a], [a])[0], a)

    def test_extreme_endpoints_leap_day_and_canonical_inputs(self):
        whole = validate("0001-01-01", "9999-12-31")
        low = validate("0001-01-01", "0001-01-02")
        leap = validate("2024-02-28", "2024-03-01")
        high = validate("9999-12-30", "9999-12-31")
        result = intersect([whole], [high, leap, low])
        self.assertEqual(result, (low, leap, high))
        self.assertIsNot(result[0], low)
        self.assertEqual(intersect([whole], [whole]), (whole,))
        self.assertEqual(intersect([validate("۲۰۲۴-۰۲-۲۸", "۲۰۲۴-۰۳-۰۱")],
                                   [validate("2024-02-29", "2024-03-02")]),
                         (validate("2024-02-29", "2024-03-01"),))

    def test_maximum_output_and_per_side_bounds(self):
        base = date(2030, 1, 1)
        def interval(begin, end):
            return validate((base+timedelta(days=begin)).isoformat(),
                            (base+timedelta(days=end)).isoformat())
        first = [interval(i*4,i*4+3) for i in range(128)]
        second = [interval(i*4+2,i*4+5) for i in range(128)]
        result = intersect(first, second)
        self.assertEqual(len(result), 255)
        self.assertEqual(values(result), day_reference(first, second))
        for a,b in ((first+[first[0]], []), ([], second+[second[0]])):
            with self.assertRaisesRegex(ValueError, "at most 128"):
                intersect(a,b)

    def test_both_sides_validated_even_with_empty_and_ordered_errors(self):
        good = validate("2030-01-01", "2030-01-02")
        bad = validate("invalid", "2030-01-02")
        inconsistent = validate("2030-01-01", "2030-01-02")
        object.__setattr__(inconsistent, "days", 5)
        uninitialized = object.__new__(bt.DateRangeResult)
        for invalid in (bad, inconsistent, uninitialized):
            with self.assertRaises(ValueError):
                intersect([], [invalid])
            with self.assertRaises(ValueError):
                intersect([invalid], [])
            with self.assertRaises(ValueError):
                intersect([good], [good, invalid])
        with self.assertRaises(TypeError):
            intersect([], ["2030-01-01"])
        with self.assertRaises(TypeError):
            intersect(["2030-01-01"], [bad])  # first side error wins
        with self.assertRaises(ValueError):
            intersect([bad], ["2030-01-01"])
        with self.assertRaises(TypeError):
            intersect({}, [])
        with self.assertRaises(TypeError):
            intersect([], {})
        self.assertIn("intersect_date_ranges", bt.__all__)


if __name__ == "__main__":
    unittest.main()
