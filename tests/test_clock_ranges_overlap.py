"""Ordinary recurring nominal clock window comparison fixtures."""

import unittest

import batoon as bt


class ClockRangesOverlapTests(unittest.TestCase):
    def test_reservation_preview_overlap_and_touching_boundaries(self):
        booked = bt.validate_time_range("۰۹:۰۰", "۱۱:۳۰")
        for start, end, expected in (
            ("08:00", "09:00", False),
            ("08:59", "09:01", True),
            ("09:00", "11:30", True),
            ("09:30", "10:00", True),
            ("11:00", "12:00", True),
            ("11:30", "12:30", False),
            ("12:00", "13:00", False),
            ("08:00", "13:00", True),
        ):
            requested = bt.validate_time_range(start, end)
            with self.subTest(start=start, end=end):
                self.assertIs(bt.clock_ranges_overlap(booked, requested), expected)
                self.assertIs(bt.clock_ranges_overlap(requested, booked), expected)
        self.assertEqual(booked.minutes, 150)
        self.assertEqual((booked.start, booked.end, booked.overnight),
                         ("09:00", "11:30", False))

    def test_overnight_wrap_and_midnight_exclusive(self):
        shift = bt.validate_time_range("22:00", "02:00", allow_overnight=True)
        for start, end, wraps, expected in (
            ("20:00", "22:00", False, False),
            ("21:00", "23:00", False, True),
            ("23:59", "00:00", True, True),
            ("00:00", "01:00", False, True),
            ("01:00", "03:00", False, True),
            ("02:00", "04:00", False, False),
            ("02:00", "22:00", False, False),
            ("21:00", "03:00", True, True),
            ("23:00", "01:00", True, True),
        ):
            other = bt.validate_time_range(start, end, allow_overnight=wraps)
            with self.subTest(start=start, end=end):
                self.assertIs(bt.clock_ranges_overlap(shift, other), expected)
                self.assertIs(bt.clock_ranges_overlap(other, shift), expected)

        ends_at_midnight = bt.validate_time_range("23:00", "00:00", allow_overnight=True)
        starts_at_midnight = bt.validate_time_range("00:00", "01:00")
        self.assertFalse(bt.clock_ranges_overlap(ends_at_midnight, starts_at_midnight))
        self.assertFalse(bt.clock_ranges_overlap(starts_at_midnight, ends_at_midnight))

    def test_equal_clock_interval_is_empty_even_when_overnight_allowed(self):
        for point in ("00:00", "09:00", "12:00", "23:59"):
            for wrap in (False, True):
                empty = bt.validate_time_range(point, point, allow_overnight=wrap)
                for window in (
                    bt.validate_time_range("00:00", "23:59"),
                    bt.validate_time_range("22:00", "04:00", allow_overnight=True),
                    empty,
                ):
                    self.assertFalse(bt.clock_ranges_overlap(empty, window))
                    self.assertFalse(bt.clock_ranges_overlap(window, empty))

    def test_rejected_values_are_not_treated_as_free_slots(self):
        valid = bt.validate_time_range("09:00", "11:30")
        empty = bt.validate_time_range("09:00", "09:00")
        for invalid in (
            bt.validate_time_range("bad", "11:30"),
            bt.validate_time_range("09:00", "bad"),
            bt.validate_time_range("22:00", "02:00"),
            bt.validate_time_range("09:00", "09:10", minimum_minutes=30),
        ):
            for other in (valid, empty, invalid):
                with self.assertRaises(ValueError):
                    bt.clock_ranges_overlap(invalid, other)
                with self.assertRaises(ValueError):
                    bt.clock_ranges_overlap(other, invalid)
        for raw in (None, "09:00", {}, (9, 11), True):
            with self.assertRaises(TypeError):
                bt.clock_ranges_overlap(valid, raw)
            with self.assertRaises(TypeError):
                bt.clock_ranges_overlap(raw, valid)

    def test_repeating_minute_coverage_matches_interval_comparison(self):
        # Small reference matrix spanning boundaries and overnight windows.
        points = (0, 1, 120, 540, 690, 1320, 1439)

        def clock(minute):
            hour, rest = divmod(minute, 60)
            return f"{hour:02d}:{rest:02d}"

        intervals = []
        for start in points:
            for end in points:
                result = bt.validate_time_range(clock(start), clock(end), allow_overnight=True)
                duration = (end - start) % 1440
                occupied = {(start + minute) % 1440 for minute in range(duration)}
                intervals.append((result, occupied))
        for first, left in intervals:
            for second, right in intervals:
                self.assertIs(bt.clock_ranges_overlap(first, second), bool(left & right))
