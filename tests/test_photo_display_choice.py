"""Local selection from synthetic detached photo metadata only."""
from itertools import permutations, product
import unittest

import batoon as bt
from test_offline_network import block_external_network


def photo(label, width, height, size=None):
    return bt.PhotoSize(label, "unique-" + label, width, height, size)


class PhotoDisplayChoiceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_select_smallest_sufficient_resolution(self):
        tiny = photo("tiny", 320, 240, 20_000)
        medium = photo("medium", 640, 480, 80_000)
        original = photo("original", 1920, 1080, 400_000)
        sizes = [original, tiny, medium]
        before = list(sizes)
        self.assertIs(bt.PhotoSize.choose_for_display(sizes, min_width=400, min_height=300), medium)
        self.assertIs(bt.PhotoSize.choose_for_display(sizes, min_width=320, min_height=240), tiny)
        self.assertIs(bt.PhotoSize.choose_for_display(sizes, min_width=640, min_height=480,
                                                       max_size=80_000), medium)
        self.assertIsNone(bt.PhotoSize.choose_for_display(sizes, min_width=640, min_height=480,
                                                          max_size=79_999))
        self.assertIsNone(bt.PhotoSize.choose_for_display(sizes, min_width=1921, min_height=1080))
        self.assertEqual(sizes, before)

    def test_both_dimensions_and_equal_area_size_ties(self):
        too_narrow = photo("narrow", 100, 800, 10)
        too_short = photo("short", 800, 100, 10)
        unknown = photo("unknown", 400, 200)
        smaller_known = photo("small", 200, 400, 20)
        equally_small = photo("tie", 400, 200, 20)
        larger_known = photo("large", 200, 400, 30)
        larger_area_tiny_bytes = photo("larger-area", 500, 500, 0)
        sizes = (too_narrow, too_short, unknown, larger_known, smaller_known,
                 equally_small, larger_area_tiny_bytes)
        self.assertIs(bt.PhotoSize.choose_for_display(sizes, min_width=200, min_height=200), smaller_known)
        self.assertIs(bt.PhotoSize.choose_for_display(sizes, min_width=200, min_height=200, max_size=10),
                      larger_area_tiny_bytes)
        self.assertIs(bt.PhotoSize.choose_for_display((unknown,), min_width=200, min_height=200), unknown)
        self.assertIsNone(bt.PhotoSize.choose_for_display((unknown,), min_width=200, min_height=200, max_size=1))
        self.assertIs(bt.PhotoSize.choose_for_display(sizes, min_width=200, min_height=200, max_size=0),
                      larger_area_tiny_bytes)
        self.assertIs(bt.PhotoSize.choose_for_display((equally_small, smaller_known), min_width=200,
                                                      min_height=200), equally_small)

    def test_reference_selection_across_permutations_and_limits(self):
        variants = (photo("a", 2, 4, None), photo("b", 4, 2, 1), photo("c", 2, 4, 0),
                    photo("d", 3, 3, 0), photo("e", 1, 2, 2))
        for order in permutations(variants):
            for width, height, cap in product((1, 2, 4), (1, 2, 4), (None, 0, 1)):
                candidates = [x for x in order
                              if x.width >= width and x.height >= height
                              and (cap is None or (x.file_size is not None and x.file_size <= cap))]
                if candidates:
                    # Independent sequential tiebreaks rather than implementation tuple key.
                    least_area = min(x.width * x.height for x in candidates)
                    candidates = [x for x in candidates if x.width * x.height == least_area]
                    known = [x.file_size for x in candidates if x.file_size is not None]
                    if known:
                        least_bytes = min(known)
                        candidates = [x for x in candidates if x.file_size == least_bytes]
                    expected = candidates[0]
                else:
                    expected = None
                self.assertIs(bt.PhotoSize.choose_for_display(order, min_width=width,
                                                              min_height=height, max_size=cap), expected)

    def test_bounds_metadata_and_invalid_parameters(self):
        candidate = photo("valid", 2, 2, 1)
        self.assertIsNone(bt.PhotoSize.choose_for_display((), min_width=1, min_height=1))
        self.assertIsNone(bt.PhotoSize.choose_for_display((photo("zero", 0, 1),), min_width=1, min_height=1))
        self.assertIs(bt.PhotoSize.choose_for_display([candidate] * 256, min_width=1, min_height=1), candidate)
        with self.assertRaises(ValueError):
            bt.PhotoSize.choose_for_display([candidate] * 257, min_width=1, min_height=1)
        for kwargs in ({"min_width": 0, "min_height": 1}, {"min_width": 1, "min_height": -1},
                       {"min_width": True, "min_height": 1}, {"min_width": 1, "min_height": 1.0},
                       {"min_width": 1, "min_height": 1, "max_size": -1},
                       {"min_width": 1, "min_height": 1, "max_size": False}):
            with self.assertRaises((TypeError, ValueError)):
                bt.PhotoSize.choose_for_display((candidate,), **kwargs)
        for invalid in (photo("invalid-a", -1, 2), photo("invalid-b", 2, True),
                        photo("invalid-c", 2, 2, -1), photo("invalid-d", 2, 2, "1")):
            with self.assertRaises((TypeError, ValueError)):
                bt.PhotoSize.choose_for_display((candidate, invalid), min_width=1, min_height=1)
        with self.assertRaises(TypeError):
            bt.PhotoSize.choose_for_display(("invalid",), min_width=1, min_height=1)
        with self.assertRaises(TypeError):
            bt.PhotoSize.choose_for_display(candidate, min_width=1, min_height=1)


if __name__ == "__main__":
    unittest.main()
