"""Whole developer-owned text blocks under explicit local budgets."""
from itertools import product
import unittest

import batoon as bt
from test_offline_network import block_external_network


class TextBlockPackingTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_store_entries_remain_whole(self):
        blocks = ("چای\nقیمت: ۲۰", "قهوه\nقیمت: ۳۰", "کیک\nقیمت: ۴۰")
        sep = "\n\n"
        budget = len(sep.join(blocks[:2]))
        chunks = bt.pack_text_blocks(blocks, max_chars=budget, separator=sep)
        self.assertEqual(chunks, (sep.join(blocks[:2]), blocks[2]))
        self.assertEqual(sep.join(chunks), sep.join(blocks))
        self.assertFalse(chunks[0].endswith(sep))
        self.assertFalse(chunks[1].startswith(sep))

    def test_exact_unicode_budgets_and_literal_separators(self):
        blocks = [" A ", "😀", "آ"]
        before = list(blocks)
        self.assertEqual(bt.pack_text_blocks(blocks, max_chars=20, separator="·",
                                             max_utf8_bytes=8), (" A ", "😀·آ"))
        self.assertEqual(bt.pack_text_blocks(blocks, max_chars=20, separator="😀",
                                             max_utf16_units=5), (" A ", "😀😀آ"))
        # Two components form 1+2+1 UTF-16 units with a supplementary separator.
        self.assertEqual(bt.pack_text_blocks(("a", "b"), max_chars=3, separator="😀",
                                             max_utf16_units=4), ("a😀b",))
        self.assertEqual(bt.pack_text_blocks(("a", "b"), max_chars=3, separator="😀",
                                             max_utf16_units=3), ("a", "b"))
        self.assertEqual(bt.pack_text_blocks(("a","b","c"), max_chars=2, separator=""),
                         ("ab", "c"))
        self.assertEqual(bt.pack_text_blocks(("a","b"), max_chars=2, separator="long"), ("a", "b"))
        self.assertEqual(blocks, before)

    def test_atomic_invalid_inputs_and_bounds(self):
        self.assertEqual(bt.pack_text_blocks([], max_chars=1), ())
        for blocks in (["ok", " "], ["ok", ""], ["ok", "\ud800"], ["ok", 7], "ok"):
            with self.assertRaises((TypeError, ValueError)):
                bt.pack_text_blocks(blocks, max_chars=8)
        for separator in (None, "\ud800", "x" * 65537):
            with self.assertRaises((TypeError, ValueError)):
                bt.pack_text_blocks([], max_chars=8, separator=separator)
        for limits in ({"max_chars": 0}, {"max_chars": True}, {"max_chars": 65537},
                       {"max_chars": 8, "max_utf8_bytes": -1},
                       {"max_chars": 8, "max_utf16_units": False}):
            with self.assertRaises((TypeError, ValueError)):
                bt.pack_text_blocks([], **limits)
        with self.assertRaises(ValueError):
            bt.pack_text_blocks(["first", "last block too long"], max_chars=7)
        with self.assertRaises(ValueError):
            bt.pack_text_blocks(["a", "😀"], max_chars=10, max_utf8_bytes=3)
        self.assertEqual(len(bt.pack_text_blocks(["x"] * 4096, max_chars=1)), 4096)
        with self.assertRaises(ValueError):
            bt.pack_text_blocks(["x"] * 4097, max_chars=1)
        exact = "😀" * 32768
        self.assertEqual(bt.pack_text_blocks((exact, exact), max_chars=65536, separator=""), (exact + exact,))
        with self.assertRaises(ValueError):
            bt.pack_text_blocks((exact, exact), max_chars=65536, separator=" ")
        with self.assertRaises(ValueError):
            bt.pack_text_blocks(("a", "b", "c"), max_chars=1, separator=" " * 32768)

    def test_small_exhaustive_minimum_consecutive_chunks(self):
        tokens = ("a", "آ", "😀", "bc")
        for blocks in product(tokens, repeat=3):
            for separator in ("", " ", "😀"):
                for chars, byte_limit, unit_limit in ((1, 4, 2), (3, 6, 4), (5, 8, 4), (10, 20, 20)):
                    def fits(value):
                        return (len(value) <= chars and len(value.encode("utf-8")) <= byte_limit
                                and len(value.encode("utf-16-le")) // 2 <= unit_limit)
                    candidates = []
                    for cuts in product((False, True), repeat=2):
                        first = 0
                        parts = []
                        sizes = []
                        for i, cut in enumerate(cuts + (True,), 1):
                            if cut:
                                parts.append(separator.join(blocks[first:i]))
                                sizes.append(i - first)
                                first = i
                        if all(fits(part) for part in parts):
                            candidates.append((tuple(parts), tuple(sizes)))
                    if not candidates:
                        with self.assertRaises(ValueError):
                            bt.pack_text_blocks(blocks, max_chars=chars, separator=separator,
                                                max_utf8_bytes=byte_limit, max_utf16_units=unit_limit)
                    else:
                        # Minimum chunk count, then most blocks per earlier chunk.
                        expected = min(candidates, key=lambda entry: (len(entry[0]),
                                                                      tuple(-x for x in entry[1])))[0]
                        actual = bt.pack_text_blocks(blocks, max_chars=chars, separator=separator,
                                                     max_utf8_bytes=byte_limit, max_utf16_units=unit_limit)
                        self.assertEqual(actual, expected)
                        self.assertEqual(separator.join(actual), separator.join(blocks))


if __name__ == "__main__":
    unittest.main()
