"""Pure weekday display from independent synthetic weekly minute masks."""
import random
import unittest

import batoon as bt


DAY = 1440
WEEK = 7 * DAY


def clock(minute):
    return f"{minute // 60:02d}:{minute % 60:02d}"


def fixture(windows):
    config = {}
    mask = [False] * WEEK
    for day, first, last in windows:
        config.setdefault(day, []).append((clock(first), clock(last)))
        for offset in range((last-first) % DAY):
            mask[(day*DAY+first+offset) % WEEK] = True
    return bt.WeeklyHours({day:tuple(pairs) for day,pairs in config.items()}, allow_overnight=True), mask


def expected_day(mask, day):
    result = []
    start = None
    for minute in range(DAY):
        if mask[day*DAY+minute]:
            if start is None:
                start = minute
        elif start is not None:
            result.append((start, minute))
            start = None
    if start is not None:
        result.append((start, DAY))
    return tuple(result)


class WeeklyHoursOpenWindowsTests(unittest.TestCase):
    def test_merged_display_with_overnight_wrap_and_touching(self):
        hours = bt.WeeklyHours({
            6: (("22:00","02:00"), ("23:00","01:00")),
            0: (("02:00","03:00"), ("09:00","12:00"), ("11:00","13:00")),
            1: (("23:00","00:00"),),
        }, allow_overnight=True)
        self.assertEqual(hours.open_windows(weekday=6), ((1320,1440),))
        self.assertEqual(hours.open_windows(weekday=0), ((0,180),(540,780)))
        self.assertEqual(hours.open_windows(weekday=1), ((1380,1440),))
        self.assertEqual(hours.open_windows(weekday=2), ())
        self.assertEqual(hours.open_windows(weekday=4), ())
        self.assertFalse(hours.status(weekday=2, clock="00:00").is_open)
        self.assertTrue(hours.status(weekday=0, clock="00:00").is_open)
        self.assertFalse(hours.status(weekday=0, clock="03:00").is_open)

    def test_empty_all_open_all_closed_and_clipping_at_midnight(self):
        empty = bt.WeeklyHours({0: (("12:00","12:00"),)})
        always = bt.WeeklyHours({day:(("00:00","12:00"),("12:00","00:00"))
                                 for day in range(7)}, allow_overnight=True)
        for day in range(7):
            self.assertEqual(empty.open_windows(weekday=day), ())
            self.assertEqual(always.open_windows(weekday=day), ((0,1440),))
        opens = bt.WeeklyHours({0:(("00:00","00:01"),), 6:(("23:59","00:00"),)},
                              allow_overnight=True)
        self.assertEqual(opens.open_windows(weekday=0), ((0,1),))
        self.assertEqual(opens.open_windows(weekday=6), ((1439,1440),))
        self.assertEqual(opens.open_windows(weekday=5), ())
        self.assertEqual(opens.open_windows(weekday=1), ())
        unicode = bt.WeeklyHours({0:(("۰۹:۰۰","۱۲:۰۰"),)})
        self.assertEqual(unicode.open_windows(weekday=0), ((540,720),))

    def test_weekly_bitmap_reference_for_maximum_and_random_windows(self):
        rng = random.Random(486)
        cases = [
            (),
            ((0,0,1),(6,1439,2)),
            ((6,1320,120),(0,120,180),(0,540,720)),
            tuple((day,0,720) for day in range(7)) +
            tuple((day,720,0) for day in range(7)),
            tuple((0,2*i,2*i+1) for i in range(64)),
        ]
        for count in (1, 5, 16, 32, 64):
            for _ in range(5):
                cases.append(tuple((rng.randrange(7),rng.randrange(DAY),rng.randrange(DAY))
                                   for _ in range(count)))
        for requested in cases:
            hours, mask = fixture(requested)
            rebuilt = [False]*WEEK
            for day in range(7):
                result = hours.open_windows(weekday=day)
                self.assertEqual(result, expected_day(mask,day))
                last = -1
                for first,end in result:
                    self.assertTrue(0 <= first < end <= DAY)
                    self.assertGreater(first,last)
                    last=end
                    for minute in range(first,end):
                        rebuilt[day*DAY+minute]=True
            self.assertEqual(rebuilt,mask)

    def test_weekday_validation_and_detached_configuration(self):
        windows = {0:(("09:00","17:00"),)}
        hours = bt.WeeklyHours(windows)
        windows.clear()
        self.assertEqual(hours.open_windows(weekday=0), ((540,1020),))
        for day,message in ((True,"plain integers"),("0","plain integers"),(None,"plain integers")):
            with self.assertRaisesRegex(TypeError,message):
                hours.open_windows(weekday=day)
        for day in (-1,7,100):
            with self.assertRaisesRegex(ValueError,"Monday"):
                hours.open_windows(weekday=day)
        result=hours.open_windows(weekday=0)
        self.assertIs(type(result),tuple)
        self.assertIs(type(result[0]),tuple)
        with self.assertRaises(TypeError):
            result[0][0]=0
        self.assertEqual(hours.open_windows(weekday=0), ((540,1020),))


if __name__=="__main__":
    unittest.main()
