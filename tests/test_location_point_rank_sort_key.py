"""Stable sorting of developer-owned synthetic coordinates preserves exact values."""
import random
import unittest

from batoon import Location


class LocationPointRankSortKeyTests(unittest.TestCase):
    def test_reference_rank_and_limit_with_ties(self):
        rng = random.Random(471)
        origin = Location(0, 0)
        for size in (1, 5, 20, 64, 128):
            for _ in range(10):
                points = [(rng.uniform(-2, 2), rng.uniform(-2, 2)) for _ in range(size)]
                for index in range(2, size, 3):
                    # Synthetic duplicate points ensure exact distance ties.
                    points[index] = points[index - 1]
                reference = sorted((origin.distance_meters_to(*point), index)
                                   for index, point in enumerate(points))
                for limit in (1, 3, 10, 128, None):
                    ranked = origin.rank_points(points, limit=limit)
                    self.assertEqual([(value.distance_meters, value.index) for value in ranked],
                                     reference[:limit])

    def test_native_requirement_remains(self):
        class ExampleLocation(Location):
            pass

        with self.assertRaisesRegex(TypeError, "requires a native Location"):
            ExampleLocation(0, 0).rank_points([(0, 0)])


if __name__ == "__main__":
    unittest.main()
