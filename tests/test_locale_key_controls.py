"""Native key-control scan preserves the exact validated ASCII policy."""

import unittest

import batoon as bt


class LocaleKeyControlTests(unittest.TestCase):
    def test_ascii_controls_rejected_and_non_ascii_values_unchanged(self):
        # Embed each code point between letters to distinguish the exact
        # control policy from the independent blank-whitespace rule.
        for codepoint in range(256):
            key = "prefix" + chr(codepoint) + "suffix"
            with self.subTest(codepoint=codepoint):
                if codepoint < 32 or codepoint == 127:
                    with self.assertRaisesRegex(ValueError, "without ASCII control characters"):
                        bt.LocaleCatalog({"en": {key: "text"}}, default="en")
                    catalog = bt.LocaleCatalog({"en": {"valid": "text"}}, default="en")
                    with self.assertRaisesRegex(ValueError, "without ASCII control characters"):
                        catalog.text(key)
                else:
                    catalog = bt.LocaleCatalog({"en": {key: "literal {name}"}}, default="en")
                    self.assertEqual(catalog.text(key), "literal {name}")
                    self.assertEqual(catalog.render(key, {"name": "امیر"}), "literal امیر")

    def test_unicode_boundaries_and_private_key_errors(self):
        for codepoint in (0x80, 0x85, 0x9F, 0x300, 0x200D, 0x2028, 0x2029, 0xFFFF, 0x10000, 0x1F600, 0x10FFFF):
            key = "a" + chr(codepoint) + "b"
            catalog = bt.LocaleCatalog({"en": {key: "exact"}, "fa": {key: "ترجمه"}}, default="en")
            self.assertEqual(catalog.text(key, language_code="fa-IR"), "ترجمه")
        catalog = bt.LocaleCatalog({"en": {
            "k" * 128: "ascii", "آ" * 64: "Persian", "😀" * 32: "supplementary",
        }}, default="en")
        for key, value in (("k" * 128, "ascii"), ("آ" * 64, "Persian"), ("😀" * 32, "supplementary")):
            self.assertEqual(catalog.text(key), value)
            with self.assertRaisesRegex(ValueError, "UTF-8 byte limit"):
                catalog.text(key + "a")
        for invalid in ("\ud800", "\udfff", " \u2003", " \u2028", "\x00private"):
            with self.assertRaises(ValueError) as failure:
                catalog.text(invalid)
            self.assertNotIn("private", str(failure.exception))
            self.assertIsNone(failure.exception.__context__)

    def test_non_plain_subclass_cannot_execute_custom_key_operations(self):
        class Unexpected(str):
            def encode(self, *args, **kwargs):
                raise AssertionError("custom encode should not execute")
            def strip(self, *args, **kwargs):
                raise AssertionError("custom strip should not execute")
        catalog = bt.LocaleCatalog({"en": {"valid": "value"}}, default="en")
        with self.assertRaises(TypeError):
            catalog.text(Unexpected("valid"))
        with self.assertRaises(TypeError):
            bt.LocaleCatalog({"en": {Unexpected("valid"): "value"}}, default="en")
