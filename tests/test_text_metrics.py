"""Deferred offline acceptance fixtures for pure bounded text measurement."""

import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import patch

import batoon as bt


class TextMetricsTests(unittest.TestCase):
    def assert_metrics(self, text, expected):
        metrics = bt.measure_text(text)
        self.assertIs(type(metrics), bt.TextMetrics)
        counts = (metrics.codepoints, metrics.utf8_bytes, metrics.utf16_units)
        self.assertEqual(counts, expected)
        self.assertTrue(all(type(value) is int for value in counts))
        return metrics

    def test_ascii_persian_and_supplementary_characters_have_distinct_units(self):
        for text, expected in (
            ("ABC", (3, 3, 3)),
            ("سلام", (4, 8, 4)),
            ("😀", (1, 4, 2)),
            ("Aی😀", (3, 7, 4)),
            ("", (0, 0, 0)),
            ("é", (1, 2, 1)),
            ("\u0800", (1, 3, 1)),
            ("\U0010ffff", (1, 4, 2)),
        ):
            with self.subTest(text=text):
                self.assert_metrics(text, expected)

    def test_counts_original_text_not_graphemes_markup_or_normalized_form(self):
        for text, expected in (
            ("e\u0301", (2, 3, 2)),
            ("می\u200cروم", (6, 13, 6)),
            ("👩\u200d💻", (3, 11, 5)),
            ("🇮🇷", (2, 8, 4)),
            ("\r\n\t ", (4, 4, 4)),
            ("<b>ی</b>", (8, 9, 8)),
            ("\x00A\x00", (3, 3, 3)),
            ("\ufeffA", (2, 4, 2)),
        ):
            with self.subTest(text=text):
                self.assert_metrics(text, expected)
        self.assertNotEqual(bt.measure_text("é"), bt.measure_text("e\u0301"))
        self.assertNotEqual(bt.measure_text("سلام"), bt.measure_text(" سلام "))

    def test_each_four_byte_leader_counts_one_extra_unit(self):
        leaders = "\U00010000\U00040000\U00080000\U000c0000\U00100000"
        for c in leaders:
            self.assert_metrics(c, (1, 4, 2))
        self.assert_metrics(leaders, (5, 20, 10))
        mixed = self.assert_metrics("Aی\u0800X" + leaders, (9, 27, 14))
        self.assertTrue(mixed.fits(max_codepoints=9, max_utf8_bytes=27, max_utf16_units=14))
        self.assertFalse(mixed.fits(max_utf16_units=13))

    def test_fits_checks_inclusive_independent_caller_budgets(self):
        report = self.assert_metrics("Aی😀", (3, 7, 4))
        for limits, expected in (
            ({"max_codepoints": 3}, True),
            ({"max_codepoints": 2}, False),
            ({"max_utf8_bytes": 7}, True),
            ({"max_utf8_bytes": 6}, False),
            ({"max_utf16_units": 4}, True),
            ({"max_utf16_units": 3}, False),
            ({"max_codepoints": 3, "max_utf8_bytes": 7, "max_utf16_units": 4}, True),
            ({"max_codepoints": 3, "max_utf8_bytes": 6, "max_utf16_units": 4}, False),
            ({"max_codepoints": 2, "max_utf8_bytes": 7, "max_utf16_units": 4}, False),
            ({"max_codepoints": 3, "max_utf8_bytes": 7, "max_utf16_units": 3}, False),
            ({"max_codepoints": None, "max_utf8_bytes": 7}, True),
            ({"max_codepoints": 0}, False),
            ({"max_utf8_bytes": 10**80}, True),
        ):
            with self.subTest(limits=limits):
                actual = report.fits(**limits)
                self.assertIs(type(actual), bool)
                self.assertIs(actual, expected)
        empty = bt.measure_text("")
        self.assertTrue(empty.fits(max_codepoints=0, max_utf8_bytes=0, max_utf16_units=0))

    def test_fits_rejects_all_invalid_budgets_before_comparing(self):
        report = bt.measure_text("synthetic-private-marker")

        class IntSubclass(int):
            pass

        for name in ("max_codepoints", "max_utf8_bytes", "max_utf16_units"):
            for bad in (True, False, 1.0, "4", object(), IntSubclass(4)):
                with self.subTest(name=name, bad_type=type(bad)):
                    with self.assertRaises(TypeError) as caught:
                        report.fits(**{name: bad})
                    self.assertNotIn("synthetic-private-marker", str(caught.exception))
            for bad in (-1, -(10**80)):
                with self.assertRaises(ValueError) as caught:
                    report.fits(**{name: bad})
                self.assertNotIn("synthetic-private-marker", str(caught.exception))

        # A failed first comparison cannot hide an invalid later option.
        with self.assertRaises(ValueError):
            report.fits(max_codepoints=0, max_utf8_bytes=-1)
        with self.assertRaises(TypeError):
            report.fits(max_codepoints=0, max_utf16_units=True)
        with self.assertRaises(ValueError):
            report.fits()
        with self.assertRaises(ValueError):
            report.fits(max_codepoints=None, max_utf8_bytes=None, max_utf16_units=None)
        with self.assertRaises(TypeError):
            report.fits(10)
        self.assertEqual((report.codepoints, report.utf8_bytes, report.utf16_units), (24, 24, 24))

    def test_measurement_limit_and_no_io(self):
        with patch("builtins.open", side_effect=AssertionError("measure_text must not open files")), \
                patch("os.system", side_effect=AssertionError("measure_text must not execute a shell")):
            self.assert_metrics("Aی😀", (3, 7, 4))
        self.assert_metrics("x" * 65536, (65536, 65536, 65536))
        self.assert_metrics("😀" * 65536, (65536, 262144, 131072))

        class TextSubclass(str):
            def encode(self, *args, **kwargs):
                raise AssertionError("nonplain strings must not execute hooks")

        for bad in (None, True, 3, b"abc", TextSubclass("synthetic-private-marker")):
            with self.assertRaises(TypeError) as caught:
                bt.measure_text(bad)
            self.assertNotIn("synthetic-private-marker", str(caught.exception))
        for bad in (
            "x" * 65537,
            "😀" * 65537,
            "synthetic-private-marker\ud800",
            "synthetic-private-marker\udfff",
        ):
            with self.assertRaises(ValueError) as caught:
                bt.measure_text(bad)
            self.assertNotIn("synthetic-private-marker", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)

    def test_immutable_count_only_result_and_original_factory_contract(self):
        raw = "synthetic-private-marker"
        metrics = self.assert_metrics(raw, (24, 24, 24))
        self.assertEqual(metrics, bt.measure_text("x" * 24))
        self.assertEqual(hash(metrics), hash(bt.measure_text("x" * 24)))
        self.assertNotIn(raw, repr(metrics))
        self.assertIn("24", repr(metrics))
        self.assertFalse(hasattr(metrics, "__dict__"))
        for attr in ("codepoints", "utf8_bytes", "utf16_units"):
            with self.assertRaises(FrozenInstanceError):
                setattr(metrics, attr, 0)
        with self.assertRaises(TypeError):
            bt.TextMetrics()
        with self.assertRaises(TypeError):
            metrics.__init__()
        self.assertEqual((metrics.codepoints, metrics.utf8_bytes, metrics.utf16_units), (24, 24, 24))
