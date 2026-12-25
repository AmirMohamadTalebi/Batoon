"""Deferred equivalence fixtures for exact-string wire surrogate scanning."""
import unittest

from batoon.client import _wire_unicode


class WireUnicodeOptimizationTests(unittest.TestCase):
    def test_exact_string_matches_old_inclusive_surrogate_check(self):
        for text in (
            "", "ordinary ASCII\x00", "سلام", "😀", "\U00010000", "\U0010ffff",
            "\ud7ff", "\ud800", "\udfff", "\ue000",
            "\ud800\udc00", "abc\ud800xyz", "\udfffx",
            "فارسی\udfff", "\ud7ff\ue000",
        ):
            with self.subTest(text=repr(text)):
                expected = not any(0xD800 <= ord(char) <= 0xDFFF for char in text)
                self.assertIs(_wire_unicode(text), expected)

    def test_string_subclass_iteration_hooks_are_not_bypassed(self):
        class CustomText(str):
            def __iter__(self):
                return iter(("\ud800",))

        class CustomValidText(str):
            def __iter__(self):
                return iter(("a",))

        class RaisingText(str):
            def __iter__(self):
                raise RuntimeError("synthetic iterator failure")

        self.assertIs(_wire_unicode(CustomText("ASCII")), False)
        self.assertIs(_wire_unicode(CustomValidText("\ud800")), True)
        with self.assertRaisesRegex(RuntimeError, "synthetic iterator failure"):
            _wire_unicode(RaisingText("ASCII"))

    def test_other_iterable_and_invalid_element_keep_legacy_behavior(self):
        self.assertIs(_wire_unicode(["a", "ب"]), True)
        self.assertIs(_wire_unicode(["\ud800"]), False)
        with self.assertRaises(TypeError):
            _wire_unicode(["two characters"])
