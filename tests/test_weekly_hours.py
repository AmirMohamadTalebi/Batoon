"""Ordinary synthetic nominal weekly windows; no current clock or provider."""
import copy
from dataclasses import FrozenInstanceError
import pickle
import unittest

import batoon as bt
from test_offline_network import block_external_network


class WeeklyHoursTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def check(self, hours, day, clock, expected):
        status = hours.status(weekday=day, clock=clock)
        self.assertEqual((status.is_open, status.minutes_until_change), expected)

    def test_store_hours_practical(self):
        hours = bt.WeeklyHours({0: (("09:00", "17:00"),),
                               4: (("22:00", "02:00"),)}, allow_overnight=True)
        self.check(hours, 0, "08:59", (False, 1))
        self.check(hours, 0, "09:00", (True, 480))
        self.check(hours, 0, "16:59", (True, 1))
        self.check(hours, 0, "17:00", (False, 4 * 1440 + 5 * 60))
        self.check(hours, 4, "۲۳:۰۰", (True, 180))
        self.check(hours, 5, "01:59", (True, 1))
        self.check(hours, 5, "02:00", (False, 2 * 1440 + 7 * 60))

    def test_overlap_adjacency_across_midnight_and_week_wrap(self):
        hours = bt.WeeklyHours({
            6: (("23:00", "01:00"), ("22:00", "00:30")),
            0: (("01:00", "02:00"), ("01:30", "03:00")),
        }, allow_overnight=True)
        self.check(hours, 6, "21:59", (False, 1))
        self.check(hours, 6, "22:00", (True, 300))
        self.check(hours, 6, "23:59", (True, 181))
        self.check(hours, 0, "00:00", (True, 180))
        self.check(hours, 0, "03:00", (False, 6 * 1440 + 19 * 60))

        closes_at_zero = bt.WeeklyHours({6: (("23:30", "00:00"),)}, allow_overnight=True)
        self.check(closes_at_zero, 6, "23:30", (True, 30))
        self.check(closes_at_zero, 0, "00:00", (False, 6 * 1440 + 23 * 60 + 30))
        opens_at_zero = bt.WeeklyHours({0: (("00:00", "00:30"),)})
        self.check(opens_at_zero, 6, "23:59", (False, 1))
        self.check(opens_at_zero, 0, "00:00", (True, 30))

    def test_empty_constant_and_capacity(self):
        empty = bt.WeeklyHours({0: (("12:00", "12:00"),), 6: ()})
        self.check(empty, 0, "12:00", (False, None))
        always = bt.WeeklyHours({day: (("00:00", "12:00"), ("12:00", "00:00"))
                                 for day in range(7)}, allow_overnight=True)
        self.check(always, 0, "00:00", (True, None))
        self.check(always, 6, "23:59", (True, None))
        bounded = bt.WeeklyHours({0: (("00:00", "00:01"),) * 64})
        self.check(bounded, 0, "00:00", (True, 1))
        with self.assertRaises(ValueError):
            bt.WeeklyHours({0: (("00:00", "00:01"),) * 64, 1: (("00:00", "00:00"),)})

    def test_ordinary_invalid_input_and_immutability(self):
        for windows in ({-1: ()}, {7: ()}, {False: ()}, {0: [("09:00", "10:00")]},
                        {0: (("24:00", "10:00"),)}, {0: (("9:00", "10:00"),)},
                        {1: (("22:00", "02:00"),)}, {0: (("09:00",),)},
                        {0: ((9, "10:00"),)}, {0: (["09:00", "10:00"],)}):
            with self.assertRaises((TypeError, ValueError)):
                bt.WeeklyHours(windows)
        with self.assertRaises(TypeError):
            bt.WeeklyHours({}, allow_overnight=1)
        windows = {0: (("09:00", "17:00"),)}
        hours = bt.WeeklyHours(windows)
        windows[0] = ()
        status = hours.status(weekday=0, clock="10:00")
        self.assertEqual((status.is_open, status.minutes_until_change), (True, 420))
        for day, clock in ((True, "10:00"), (7, "10:00"), (0, "24:00"), (0, " 10:00"),
                           (0, "10:00:00"), (0, 1000)):
            with self.assertRaises((TypeError, ValueError)):
                hours.status(weekday=day, clock=clock)
        self.assertIs(copy.copy(hours), hours)
        self.assertIs(copy.deepcopy(status), status)
        with self.assertRaises(FrozenInstanceError):
            status.is_open = False
        with self.assertRaises(TypeError):
            hours.__init__({})
        for obj in (hours, status):
            with self.assertRaises(TypeError):
                pickle.dumps(obj)
            with self.assertRaises(TypeError):
                obj.__setstate__({})

    def test_full_week_minute_grid_against_simple_independent_oracle(self):
        # Plain minute masks using the explicit requested windows, not the
        # implementation's segment merging, sorting or binary search.
        fixtures = (
            ((0, 0, 1), (6, 1439, 2)),
            ((1, 200, 500), (1, 500, 550), (3, 1000, 100), (4, 90, 150)),
            ((6, 1380, 60), (0, 60, 120), (6, 1320, 30)),
            ((0, 0, 0),),
            tuple((day, 0, 720) for day in range(7)) + tuple((day, 720, 0) for day in range(7)),
        )
        size = 7 * 1440
        for windows in fixtures:
            config = {}
            mask = [False] * size
            def clock(minute):
                return f"{minute // 60:02d}:{minute % 60:02d}"
            for day, start, end in windows:
                config.setdefault(day, []).append((clock(start), clock(end)))
                span = (end - start) % 1440
                for offset in range(span):
                    mask[(day * 1440 + start + offset) % size] = True
            hours = bt.WeeklyHours({d: tuple(w) for d, w in config.items()}, allow_overnight=True)
            distances = [None] * size
            # Traverse two weeks backwards; one full ring supplies each
            # next change, even when the interval wraps Sunday/Monday.
            next_change = None
            for index in range(2 * size - 1, -1, -1):
                if mask[index % size] != mask[(index + 1) % size]:
                    next_change = index + 1
                if index < size:
                    distances[index] = None if next_change is None else next_change - index
            for minute in range(size):
                self.check(hours, minute // 1440, clock(minute % 1440),
                           (mask[minute], distances[minute]))


if __name__ == "__main__":
    unittest.main()
