"""Deferred offline acceptance fixtures for pure bounded plain-text splitting."""

import unittest
from unittest.mock import patch

import batoon as bt


class SplitTextTests(unittest.TestCase):
    def assert_parts(self, text, max_chars, expected=None):
        parts = bt.split_text(text, max_chars=max_chars)
        self.assertIs(type(parts), tuple)
        self.assertTrue(all(type(part) is str and 0 < len(part) <= max_chars for part in parts))
        self.assertEqual("".join(parts), text)
        self.assertTrue(all(len(part) >= (max_chars + 1) // 2 for part in parts[:-1]))
        if expected is not None:
            self.assertEqual(parts, expected)
        if text:
            self.assertTrue(parts)
        else:
            self.assertEqual(parts, ())
        return parts

    def test_prefer_latest_lf_over_later_whitespace_inside_latter_half(self):
        self.assert_parts("abc\nx yzTAIL", 8, ("abc\n", "x yzTAIL"))
        self.assert_parts("ab\ncd\n xTAIL", 8, ("ab\ncd\n", " xTAIL"))
        # Exact boundary after 4 chars (half of 8) is eligible.
        self.assert_parts("abc\n12345678", 8, ("abc\n", "12345678"))
        # An early newline alone would cause a tiny chunk, so hard-cut instead.
        self.assert_parts("a\nbcdefgTAIL", 8, ("a\nbcdefg", "TAIL"))
        # An odd maximum uses ceil(max/2), not floor.
        self.assert_parts("ab\ncdefXYZ", 7, ("ab\ncdef", "XYZ"))
        self.assert_parts("abc\ndefXYZ", 7, ("abc\n", "defXYZ"))
        # A final remainder that already fits is never split unnecessarily.
        self.assert_parts("abc\nx ", 8, ("abc\nx ",))
        self.assert_parts("1234567\nNEXT", 8, ("1234567\n", "NEXT"))

    def test_latest_unicode_whitespace_included_and_long_tokens_force_max_cut(self):
        self.assert_parts("abc\u2003def!", 6, ("abc\u2003", "def!"))
        self.assert_parts("ab c deTAIL", 7, ("ab c ", "deTAIL"))
        self.assert_parts("abc\tdef!", 6, ("abc\t", "def!"))
        self.assert_parts("abc\u00a0def!", 6, ("abc\u00a0", "def!"))
        self.assert_parts("abc\rdef!", 6, ("abc\r", "def!"))
        self.assert_parts("abc\u2028def!", 6, ("abc\u2028", "def!"))
        # LF outranks other Unicode line separators too.
        self.assert_parts("abc\nx\u2028yzTAIL", 8, ("abc\n", "x\u2028yzTAIL"))
        self.assert_parts("abcdefghijk", 4, ("abcd", "efgh", "ijk"))
        self.assert_parts("a bcdefgh", 5, ("a bcd", "efgh"))

    def test_persian_emoji_combining_and_crlf_preserve_codepoints_not_grapheme_boundaries(self):
        persian = "  سلام دنیا\r\nبرنامه\u200cنویسی پایتون\n\nمتنِ فارسی  "
        for limit in (1, 2, 3, 5, 11, 17, 100):
            with self.subTest(limit=limit):
                self.assert_parts(persian, limit)
        combined = "e\u0301👩\u200d💻\r\n"
        self.assert_parts(combined, 1, tuple(combined))
        self.assert_parts("می\u200cروم", 3, ("می\u200c", "روم"))
        self.assert_parts("abc\r\ndef", 4, ("abc\r", "\ndef"))
        self.assert_parts("abc\r\ndef", 5, ("abc\r\n", "def"))
        self.assertEqual(bt.split_text("😀😀", max_chars=1), ("😀", "😀"))

    def test_repeated_whitespace_empty_and_plain_markup_are_not_changed(self):
        for text in (
            "   \n\n\t  ", "\u2003" * 17, "  lead  middle  trailing  ",
            "\r\n\r\n", "  ", "\x00A\x00", "<b>متن فارسی</b>",
            '{"value":"synthetic-private-marker"}',
        ):
            for limit in (1, 2, 4, 10, 100):
                with self.subTest(limit=limit):
                    self.assert_parts(text, limit)
        self.assert_parts("", 1, ())
        self.assert_parts("", 65536, ())
        self.assert_parts("   ", 1, (" ", " ", " "))
        self.assert_parts("exact", 5, ("exact",))

    def test_no_io_and_exact_bounds_for_input_and_output_counts(self):
        with patch("builtins.open", side_effect=AssertionError("split_text must not open files")), \
                patch("os.system", side_effect=AssertionError("split_text must not run a shell")):
            self.assert_parts("متن کوتاه با فاصله", 4)
        self.assert_parts("x" * 65536, 65536, ("x" * 65536,))
        # 65536 Unicode scalar values, each four UTF-8 bytes.
        self.assert_parts("😀" * 65536, 65536, ("😀" * 65536,))
        maximum_chunks = self.assert_parts("x" * 4096, 1)
        self.assertEqual(len(maximum_chunks), 4096)
        self.assert_parts("x" * 8192, 2, ("xx",) * 4096)
        self.assert_parts("x" * 65536, 16, ("x" * 16,) * 4096)
        # Prefer whitespace cuts even if this means hitting the chunk count
        # cap earlier than a hard-cut-only implementation would.
        self.assert_parts("a " * 4096, 3, ("a ",) * 4096)

    def test_bad_configuration_and_text_raise_neutral_errors_without_partial_result(self):
        class TextSubclass(str):
            def encode(self, *args, **kwargs):
                raise AssertionError("nonplain strings must not execute hooks")

        class IntSubclass(int):
            pass

        for text in (None, True, 3, b"abc", TextSubclass("synthetic-private-marker")):
            with self.assertRaises(TypeError) as caught:
                bt.split_text(text, max_chars=4)
            self.assertNotIn("synthetic-private-marker", str(caught.exception))
        for max_chars in (None, True, False, 1.0, "4", IntSubclass(4)):
            with self.assertRaises(TypeError):
                bt.split_text("synthetic-private-marker", max_chars=max_chars)
        for max_chars in (0, -1, 65537, 10**80):
            with self.assertRaises(ValueError):
                bt.split_text("", max_chars=max_chars)
        for text, max_chars in (
            ("x" * 65537, 65536),
            ("😀" * 65537, 65536),
            ("synthetic-private-marker\ud800", 4),
            ("synthetic-private-marker\udfff", 65536),
            ("x" * 4097, 1),
            ("x" * 8193, 2),
            ("a " * 4097, 3),
        ):
            with self.assertRaises(ValueError) as caught:
                bt.split_text(text, max_chars=max_chars)
            self.assertNotIn("synthetic-private-marker", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
        with self.assertRaises(TypeError):
            bt.split_text("text", 4)
        with self.assertRaises(TypeError):
            bt.split_text("text")
