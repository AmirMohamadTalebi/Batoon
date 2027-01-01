"""Pure local spherical comparisons of synthetic origin/static pickup points."""
from dataclasses import FrozenInstanceError
import unittest

import batoon as bt
from test_offline_network import block_external_network


class LocationPointRankingTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_rank_exact_computed_ties_and_preserve_input(self):
        origin = bt.Location(0.0, 0.0, horizontal_accuracy=99.0)
        points = [(0.0, 0.02), (0.0, 0.01), (0.0, -0.01), (0.0, 0.0)]
        original = list(points)
        ranked = origin.rank_points(points)
        self.assertEqual([entry.index for entry in ranked], [3, 1, 2, 0])
        self.assertEqual(ranked[0].distance_meters, 0)
        self.assertEqual(ranked[1].distance_meters, ranked[2].distance_meters)
        self.assertAlmostEqual(ranked[1].distance_meters, 1111.949, places=2)
        for entry in ranked:
            self.assertEqual(entry.distance_meters, origin.distance_meters_to(*points[entry.index]))
            self.assertNotIn("distance_meters", repr(entry))
        self.assertEqual(points, original)
        points.clear()
        self.assertEqual([entry.index for entry in ranked], [3, 1, 2, 0])
        with self.assertRaises(FrozenInstanceError):
            ranked[1].index = 8

    def test_limit_and_dateline_polar_distances_reuse_existing_formula(self):
        origin = bt.Location(0.0, 179.9)
        points = ((0.0, -179.9), (0.0, 179.99), (0.0, 0.0))
        ranked = origin.rank_points(points)
        self.assertEqual(tuple(entry.index for entry in ranked), (1, 0, 2))
        self.assertEqual(origin.rank_points(points, limit=1), ranked[:1])
        self.assertEqual(origin.rank_points(points, limit=128), ranked)
        pole = bt.Location(90.0, 0.0)
        polar = pole.rank_points([(89.0, 0.0), (89.0, 180.0), (89.0, -180.0)])
        self.assertEqual([entry.index for entry in polar], [0, 1, 2])
        self.assertEqual(len({entry.distance_meters for entry in polar}), 1)

    def test_all_points_validated_even_beyond_limit(self):
        origin = bt.Location(0.0, 0.0)
        for points in ([(0.0, 0.0), (91.0, 0.0)], [(0.0, 0.0), (0.0, float("nan"))],
                       [(0.0, 0.0), (float("inf"), 0.0)]):
            with self.assertRaises(ValueError):
                origin.rank_points(points, limit=1)
        for points in ([(0.0, 0.0), (False, 1.0)], [(0.0, 0.0), [1.0, 0.0]],
                       [(0.0, 0.0), (1.0,)], {"point": (0.0, 0.0)}):
            with self.assertRaises(TypeError):
                origin.rank_points(points, limit=1)
        with self.assertRaises(ValueError):
            bt.Location(91.0, 0.0).rank_points([(0.0, 0.0)])

    def test_bounded_static_point_count_and_limit(self):
        origin = bt.Location(0.0, 0.0)
        points = [(0.0, 0.0)] * 128
        self.assertEqual([entry.index for entry in origin.rank_points(points)], list(range(128)))
        for invalid in ([], points + [(0.0, 0.0)]):
            with self.assertRaises(ValueError):
                origin.rank_points(invalid)
        for limit in (0, 129, -1):
            with self.assertRaises(ValueError):
                origin.rank_points(points, limit=limit)
        for limit in (True, 1.0):
            with self.assertRaises(TypeError):
                origin.rank_points(points, limit=limit)
