"""Deferred offline acceptance fixtures for multiple plain-text chunk budgets."""

import unittest
from unittest.mock import patch

import batoon as bt


class SplitTextBudgetTests(unittest.TestCase):
    def assert_parts(self, text, max_chars, *, max_utf8_bytes=None, max_utf16_units=None, expected=None):
        parts = bt.split_text(text, max_chars=max_chars, max_utf8_bytes=max_utf8_bytes,
                              max_utf16_units=max_utf16_units)
        self.assertIs(type(parts), tuple)
        self.assertEqual("".join(parts), text)
        for part in parts:
            self.assertIs(type(part), str)
            self.assertTrue(0 < len(part) <= max_chars)
            if max_utf8_bytes is not None:
                self.assertLessEqual(len(part.encode("utf-8")), max_utf8_bytes)
            if max_utf16_units is not None:
                self.assertLessEqual(len(part.encode("utf-16-le")) // 2, max_utf16_units)
        if expected is not None:
            self.assertEqual(parts, expected)
        if text:
            self.assertTrue(parts)
        else:
            self.assertEqual(parts, ())
        return parts

    def test_independent_byte_unit_and_character_limits(self):
        self.assert_parts("سلام دنیا", 20, max_utf8_bytes=9, expected=("سلام ", "دنیا"))
        self.assert_parts("Aی😀B", 10, max_utf8_bytes=4, expected=("Aی", "😀", "B"))
        self.assert_parts("Aی😀B", 10, max_utf16_units=2, expected=("Aی", "😀", "B"))
        self.assert_parts("Aی😀B", 10, max_utf8_bytes=5, max_utf16_units=3, expected=("Aی", "😀B"))
        self.assert_parts("😀A😀B", 10, max_utf8_bytes=5, max_utf16_units=3, expected=("😀A", "😀B"))
        self.assert_parts("😀A😀B", 10, max_utf8_bytes=4, max_utf16_units=3, expected=("😀", "A", "😀", "B"))
        self.assert_parts("😀😀", 10, max_utf8_bytes=4, max_utf16_units=4, expected=("😀", "😀"))
        self.assert_parts("😀😀", 10, max_utf8_bytes=8, max_utf16_units=2, expected=("😀", "😀"))
        self.assert_parts("Aی😀B", 2, max_utf8_bytes=99, max_utf16_units=99, expected=("Aی", "😀B"))
        self.assert_parts("abc😀d", 3, max_utf8_bytes=100, max_utf16_units=3, expected=("abc", "😀d"))

    def test_wide_budget_probe_discards_only_partial_final_scalar(self):
        self.assert_parts("a" * 8 + "😀" + "b" * 8, 50, max_utf8_bytes=11,
                          expected=("a" * 8, "😀" + "b" * 7, "b"))
        self.assert_parts("a" * 8 + "😀" + "b" * 8, 50, max_utf16_units=9,
                          expected=("a" * 8, "😀" + "b" * 7, "b"))
        self.assert_parts("a" * 8 + "😀" + "b" * 9, 50, max_utf8_bytes=13, max_utf16_units=10,
                          expected=("a" * 8 + "😀", "b" * 9))
        # Capacity is measured in code units/bytes, not graphemes, and
        # BOM-like and noncharacter scalars remain untouched.
        self.assert_parts("\ufeff" * 4 + "\uffff" + "👩\u200d💻", 50, max_utf8_bytes=13,
                          expected=("\ufeff" * 4, "\uffff👩\u200d", "💻"))

    def test_preferred_separator_uses_actual_maximal_viable_window(self):
        # The first nine-byte window has five code points; LF at its third
        # code point is eligible despite the nominal character limit of 20.
        self.assert_parts("آب\nکیک ", 20, max_utf8_bytes=9, expected=("آب\n", "کیک "))
        # LF outranks the later space in the first viable window. The next
        # viable window has six code points, so its third (space) is eligible.
        self.assert_parts("ab\nیی xEND", 20, max_utf8_bytes=8, expected=("ab\n", "یی ", "xEND"))
        # Latter half excludes a too-early newline, avoiding a tiny chunk.
        self.assert_parts("a\nییییNEXT", 20, max_utf8_bytes=10, expected=("a\nیییی", "NEXT"))
        # The whitespace boundary is based on actual viable UTF-16 window.
        self.assert_parts("😀a\t😀bZ", 20, max_utf16_units=5, expected=("😀a\t", "😀bZ"))
        # Unicode whitespace remains in the previous chunk.
        self.assert_parts("abc\u2003def!", 20, max_utf8_bytes=6, expected=("abc\u2003", "def!"))
        # If all remaining text fits, prefer the whole remainder over a cut.
        self.assert_parts("آب\n ", 20, max_utf8_bytes=6, max_utf16_units=4, expected=("آب\n ",))
        self.assert_parts("ab\ncd ", 6, max_utf8_bytes=6, max_utf16_units=6, expected=("ab\ncd ",))

    def test_old_omitted_budgets_and_lossless_unformatted_unicode(self):
        for text in (
            "abc\nx yzTAIL", "abc\u2003def!", "  سلام دنیا\r\nبرنامه\u200cنویسی ",
            "e\u0301👩\u200d💻\r\n", " <b>ی</b> ", "", "\x00A\x00",
        ):
            for limit in (1, 2, 4, 8, 100):
                with self.subTest(limit=limit):
                    self.assertEqual(
                        bt.split_text(text, max_chars=limit),
                        self.assert_parts(text, limit),
                    )
                    # Sufficiently large explicit budgets cannot change the
                    # existing character-only split for this small text.
                    self.assertEqual(
                        bt.split_text(text, max_chars=limit),
                        self.assert_parts(text, limit, max_utf8_bytes=10**80, max_utf16_units=10**80),
                    )
        self.assert_parts("e\u0301", 10, max_utf8_bytes=2, expected=("e", "\u0301"))
        self.assert_parts("👩\u200d💻", 10, max_utf16_units=2, expected=("👩", "\u200d", "💻"))
        self.assert_parts("\r\n", 10, max_utf8_bytes=1, expected=("\r", "\n"))
        self.assert_parts("   ", 10, max_utf16_units=1, expected=(" ", " ", " "))
        mixed = "  سلام\u200cدنیا\r\n <b>متن</b> 👩\u200d💻 \t  "
        for chars in (1, 3, 10, 100):
            for bytes_limit, units_limit in ((4, 2), (7, 5), (11, 6), (None, 3), (6, None)):
                with self.subTest(chars=chars, bytes_limit=bytes_limit, units_limit=units_limit):
                    self.assert_parts(mixed, chars, max_utf8_bytes=bytes_limit, max_utf16_units=units_limit)

    def test_impossible_single_codepoint_raises_neutral_no_partial_result(self):
        marker = "synthetic-private-marker"
        for text, limits in (
            ("ی", {"max_utf8_bytes": 1}),
            ("😀", {"max_utf8_bytes": 3}),
            ("😀", {"max_utf16_units": 1}),
            (marker + "😀", {"max_utf8_bytes": 3}),
            (marker + "😀", {"max_utf8_bytes": 4, "max_utf16_units": 1}),
            ("e\u0301", {"max_utf8_bytes": 1}),
        ):
            with self.subTest(limits=limits):
                with self.assertRaises(ValueError) as caught:
                    bt.split_text(text, max_chars=10, **limits)
                self.assertNotIn(marker, str(caught.exception))
                self.assertIsNone(caught.exception.__context__)

    def test_all_options_validated_before_text_even_when_empty(self):
        class IntSubclass(int):
            pass

        marker = "synthetic-private-marker"
        for name in ("max_utf8_bytes", "max_utf16_units"):
            for bad in (True, False, "4", 1.0, IntSubclass(4), object()):
                with self.assertRaises(TypeError) as caught:
                    bt.split_text(marker, max_chars=4, **{name: bad})
                self.assertNotIn(marker, str(caught.exception))
            for bad in (0, -1, -(10**80)):
                for text in ("", marker):
                    with self.assertRaises(ValueError):
                        bt.split_text(text, max_chars=4, **{name: bad})
        self.assert_parts("", 1, max_utf8_bytes=1, max_utf16_units=1, expected=())
        self.assert_parts("", 65536, max_utf8_bytes=10**80, max_utf16_units=10**80, expected=())
        # Bad optional configuration is rejected before strict UTF-8 input
        # validation even when the malformed input cannot be encoded.
        with self.assertRaises(TypeError):
            bt.split_text(marker + "\ud800", max_chars=4, max_utf8_bytes="bad")
        with self.assertRaises(ValueError):
            bt.split_text("", max_chars=0, max_utf8_bytes=1)
        with self.assertRaises(TypeError):
            bt.split_text("text", max_chars=4, max_utf8_bytes=1, max_utf16_units=False)
        with self.assertRaises(TypeError):
            bt.split_text("text", max_utf8_bytes=4)
        with self.assertRaises(TypeError):
            bt.split_text("text", 4, 4)

    def test_common_bounds_and_budget_induced_chunk_limit_no_io(self):
        with patch("builtins.open", side_effect=AssertionError("split_text must not open files")), \
                patch("os.system", side_effect=AssertionError("split_text must not execute a shell")):
            self.assert_parts("متن 😀", 8, max_utf8_bytes=6, max_utf16_units=3)
        text = "😀" * 65536
        self.assert_parts(text, 65536, max_utf8_bytes=262144, max_utf16_units=131072, expected=(text,))
        self.assertEqual(len(self.assert_parts("😀" * 4096, 65536, max_utf8_bytes=4)), 4096)
        self.assertEqual(len(self.assert_parts("😀" * 4096, 65536, max_utf16_units=2)), 4096)
        self.assertEqual(len(self.assert_parts("ی" * 8192, 65536, max_utf8_bytes=4)), 4096)
        marker = "synthetic-private-marker"
        for text, limits in (
            ("😀" * 4097, {"max_utf8_bytes": 4}),
            ("😀" * 4097, {"max_utf16_units": 2}),
            ("ی" * 8193, {"max_utf8_bytes": 4}),
            ("x" * 65537, {"max_utf8_bytes": 10**80}),
            ("😀" * 65537, {"max_utf16_units": 10**80}),
            (marker + "\ud800", {"max_utf8_bytes": 4}),
        ):
            with self.subTest(limits=limits):
                with self.assertRaises(ValueError) as caught:
                    bt.split_text(text, max_chars=65536, **limits)
                self.assertNotIn(marker, str(caught.exception))
                self.assertIsNone(caught.exception.__context__)
