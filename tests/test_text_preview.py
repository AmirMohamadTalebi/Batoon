"""Pure bounded plain-text previews; no provider length assumptions."""
import random
import unittest

import batoon as bt
from test_offline_network import block_external_network


class TextPreviewTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_persian_product_title_and_custom_suffix_examples(self):
        title = "سلام 😀 فروشگاه"
        self.assertEqual(bt.truncate_text(title, max_chars=7), "سلام 😀…")
        self.assertEqual(bt.truncate_text(title, max_chars=7, max_utf8_bytes=16,
                                          max_utf16_units=8), "سلام 😀…")
        self.assertEqual(bt.truncate_text(title, max_chars=7, max_utf8_bytes=13), "سلام …")
        self.assertEqual(bt.truncate_text(title, max_chars=7, max_utf16_units=7), "سلام …")
        self.assertEqual(bt.truncate_text("New product title", max_chars=7, suffix="..."), "New ...")
        self.assertEqual(bt.truncate_text(title, max_chars=7, suffix=""), "سلام 😀 ")

    def test_original_fits_and_suffix_is_only_added_on_truncation(self):
        text = "سلام 😀"
        result = bt.truncate_text(text, max_chars=6, max_utf8_bytes=13, max_utf16_units=7)
        self.assertIs(result, text)
        self.assertEqual(bt.truncate_text("A", max_chars=1, suffix="long suffix"), "A")
        self.assertEqual(bt.truncate_text("", max_chars=0), "")
        self.assertEqual(bt.truncate_text("    ", max_chars=4, max_utf8_bytes=4), "    ")
        self.assertEqual(bt.truncate_text("A", max_chars=1, max_utf8_bytes=1, suffix="😀"), "A")

    def test_zero_budgets_and_impossible_suffix(self):
        for limits in ({"max_chars": 0}, {"max_chars": 4, "max_utf8_bytes": 0},
                       {"max_chars": 4, "max_utf16_units": 0}):
            self.assertEqual(bt.truncate_text("text", suffix="", **limits), "")
            with self.assertRaises(ValueError):
                bt.truncate_text("text", **limits)
        self.assertEqual(bt.truncate_text("😀A", max_chars=1), "…")
        self.assertEqual(bt.truncate_text("😀A", max_chars=1, max_utf8_bytes=1, suffix=""), "")
        self.assertEqual(bt.truncate_text("😀A", max_chars=2, max_utf16_units=1, suffix=""), "")
        self.assertEqual(bt.truncate_text("ABCDE", max_chars=3, suffix="..."), "...")
        with self.assertRaisesRegex(ValueError, "suffix cannot fit"):
            bt.truncate_text("ABCDEFG", max_chars=3, suffix="😀", max_utf8_bytes=3)
        with self.assertRaisesRegex(ValueError, "suffix cannot fit"):
            bt.truncate_text("ABCDEFG", max_chars=3, suffix="😀", max_utf16_units=1)

    def test_no_whitespace_normalization_markup_or_grapheme_inference(self):
        self.assertEqual(bt.truncate_text("  hello ", max_chars=3, suffix=""), "  h")
        self.assertEqual(bt.truncate_text("e\u0301x", max_chars=2, suffix="…"), "e…")
        self.assertEqual(bt.truncate_text("👩\u200d💻x", max_chars=2, suffix="…"), "👩…")
        self.assertEqual(bt.truncate_text("<b>sale</b>", max_chars=3, suffix=""), "<b>")
        self.assertEqual(bt.truncate_text("a\r\nb", max_chars=2, suffix=""), "a\r")
        self.assertEqual(bt.truncate_text("a\t b", max_chars=3, suffix=""), "a\t ")

    def test_invalid_types_limits_and_utf8_even_if_original_fits(self):
        class StrangeText(str):
            pass
        class StrangeInt(int):
            pass
        for value in (None, True, 8, b"hello", StrangeText("x")):
            with self.assertRaises(TypeError):
                bt.truncate_text(value, max_chars=4)
            with self.assertRaises(TypeError):
                bt.truncate_text("x", max_chars=4, suffix=value)
        for key in ("max_chars", "max_utf8_bytes", "max_utf16_units"):
            for value in (True, False, 1.5, "4", StrangeInt(4)):
                limits = {"max_chars": 4, key: value}
                with self.assertRaises(TypeError):
                    bt.truncate_text("x", **limits)
            with self.assertRaises(ValueError):
                bt.truncate_text("x", **{"max_chars": 4, key: -1})
        with self.assertRaises(TypeError):
            bt.truncate_text("x", max_chars=None)
        with self.assertRaises(ValueError):
            bt.truncate_text("x", max_chars=65537)
        for invalid in ("SYNTHETIC_PRIVATE\ud800", "x"*65537):
            with self.assertRaises(ValueError) as error:
                bt.truncate_text(invalid, max_chars=1)
            self.assertNotIn("SYNTHETIC_PRIVATE", str(error.exception))
            with self.assertRaises(ValueError):
                bt.truncate_text("x", max_chars=1, suffix=invalid)

    @staticmethod
    def fits(text, chars, bytes_, units):
        return (len(text) <= chars and (bytes_ is None or len(text.encode("utf-8")) <= bytes_)
                and (units is None or len(text.encode("utf-16-le"))//2 <= units))

    def test_small_mixed_unicode_longest_prefix_against_independent_oracle(self):
        rng = random.Random(20261231)
        alphabet = "Aی\u0800😀\n\u0301\u200c"
        for _ in range(2500):
            text = "".join(rng.choices(alphabet, k=rng.randrange(14)))
            suffix = rng.choice(("", "…", "...", "😀", "ی", " \u0301"))
            chars = rng.randrange(15)
            bytes_ = rng.choice((None, rng.randrange(30)))
            units = rng.choice((None, rng.randrange(20)))
            args = {"max_chars": chars, "max_utf8_bytes": bytes_, "max_utf16_units": units,
                    "suffix": suffix}
            if self.fits(text, chars, bytes_, units):
                expected = text
            elif not self.fits(suffix, chars, bytes_, units):
                with self.assertRaises(ValueError):
                    bt.truncate_text(text, **args)
                continue
            else:
                expected = next(text[:n]+suffix for n in range(len(text), -1, -1)
                                if self.fits(text[:n]+suffix, chars, bytes_, units))
            result = bt.truncate_text(text, **args)
            self.assertEqual(result, expected)
            self.assertTrue(self.fits(result, chars, bytes_, units))

    def test_bounded_input_and_exact_large_result(self):
        text = "😀"*65536
        self.assertIs(bt.truncate_text(text, max_chars=65536, max_utf8_bytes=262144,
                                       max_utf16_units=131072), text)
        self.assertEqual(bt.truncate_text(text, max_chars=65536, max_utf8_bytes=262143,
                                          max_utf16_units=131070), "😀"*65534+"…")
        self.assertEqual(bt.truncate_text(text, max_chars=65536, max_utf8_bytes=262144,
                                          max_utf16_units=131072, suffix="x"*65536), text)
