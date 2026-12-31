"""Preserve the wire ID policy, not a new protocol validation rule."""
import unittest

import batoon as bt
from batoon.models import _valid_wire_identifier, _raw_update_problem


class WireIdentifierNativeEquivalenceTests(unittest.TestCase):
    def test_native_and_custom_string_use_same_underlying_unicode(self):
        class CustomString(str):
            def isascii(self): raise AssertionError("validator must use underlying text")
            def strip(self): raise AssertionError("validator must use underlying text")
            def __str__(self): raise AssertionError("validator must use underlying text")
            def __iter__(self): raise AssertionError("validator must use underlying text")

        for value, expected in (
            ("", False), ("\n\t\r ", False), ("آی‌دی😀", True),
            ("x\x00\x1f\x7f", True), ("\U0010ffff", True),
            ("x\ud800", False), ("\udfff", False),
        ):
            self.assertIs(_valid_wire_identifier(value), expected)
            self.assertIs(_valid_wire_identifier(CustomString(value)), expected)
        for invalid in (None, 0, False, {}, b"id", object()):
            self.assertFalse(_valid_wire_identifier(invalid))

    def test_callback_raw_guard_preserves_existing_behavior(self):
        for identifier, expected in (
            ("native-id", None), ("آی‌دی😀", None), ("x\x00", None),
            ("", "an invalid callback query"), (" ", "an invalid callback query"),
            ("x\ud800", "an invalid callback query"),
        ):
            self.assertEqual(_raw_update_problem({"update_id": 1, "callback_query": {"id": identifier}}), expected)

    def test_media_inventory_does_not_keep_invalid_identifier(self):
        def message(value):
            return bt.Message(2, bt.Chat(1), None, {
                "document": {"file_id": "file", "file_unique_id": value},
            }, None)
        self.assertEqual(message("safe-id").inspect_media()[0].file_unique_id, "safe-id")
        self.assertEqual(message("x\ud800").inspect_media(), ())
