"""Deferred fixture coverage for malformed numeric metadata and bounded regex input."""
import re
import unittest
from unittest.mock import AsyncMock, Mock, patch

import batoon as bt


class FilterProviderBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, *, text=None, **raw):
        return bt.Message(7, bt.Chat(5, "group"), text, raw, self.bot)

    def test_numeric_maximums_do_not_match_negative_or_ill_typed_provider_values(self):
        f = bt.filters
        bound_cases = (
            ("video", "file_size", f.video(max_size=0)),
            ("document", "file_size", f.document(max_size=0)),
            ("animation", "width", f.animation(max_width=0)),
            ("sticker", "height", f.sticker(max_height=0)),
            ("audio", "duration", f.audio(max_duration=0)),
            ("voice", "duration", f.voice(max_duration=0)),
        )
        for kind, field, condition in bound_cases:
            for value in (None, -1, False, 0.0, "0"):
                with self.subTest(kind=kind, field=field, value=value):
                    self.assertFalse(condition.matches(self.message(**{kind: {field: value}})))
            self.assertTrue(condition.matches(self.message(**{kind: {field: 0}})))
            self.assertFalse(condition.matches(self.message(**{kind: {field: 1}})))
            # Existing presence checks do not require fields unrelated to the requested bound.
            self.assertTrue(getattr(f, kind).matches(self.message(**{kind: {}})))

    def test_photo_size_retains_nonnegative_bound_and_usable_photo_selection(self):
        ids = {"file_id": "id", "file_unique_id": "stable"}
        photos = [
            {**ids, "width": 1, "height": 1, "file_size": 0},
            {**ids, "width": 2, "height": 2, "file_size": -1},
            {**ids, "width": -50, "height": -50, "file_size": 0},
        ]
        condition = bt.filters.photo(max_size=0)
        self.assertFalse(condition.matches(self.message(photo=photos)))
        self.assertTrue(condition.matches(self.message(photo=photos[:1])))
        self.assertTrue(bt.filters.photo.matches(self.message(photo=photos)))

    def test_emoji_rejects_missing_literal_without_broadening_to_any_text(self):
        for value in (None, False, 7):
            with self.subTest(value=value), self.assertRaisesRegex(TypeError, "emoji.*string"):
                bt.filters.emoji(value)

        condition = bt.filters.emoji("👋")
        self.assertTrue(condition.matches(self.message(text="👋")))
        self.assertFalse(condition.matches(self.message(text="👋 سلام")))
        self.assertFalse(condition.matches(self.message(caption="👋")))

    def test_regex_cap_counts_full_codepoint_source_without_trimming(self):
        f = bt.filters
        sample = self.message(text="🌿x", caption="🌿xy")
        self.assertTrue(f.regex(r"^🌿x$", max_length=2).matches(sample))
        self.assertFalse(f.Regex(r"^🌿x$", max_length=1).matches(sample))
        self.assertFalse(f.regex(r"🌿x", source="caption", max_length=2).matches(sample))
        self.assertTrue(f.Regex(r"🌿x", source="caption", max_length=3).matches(sample))
        self.assertTrue(f.regex(r"🌿x", source="caption").matches(sample))
        self.assertTrue(f.regex(r"^$", source="caption", max_length=0).matches(self.message(caption="")))
        self.assertFalse(f.regex(r"^$", source="caption", max_length=0).matches(self.message(text="")))
        for value, error in ((False, TypeError), (2.0, TypeError), ("2", TypeError), (-1, ValueError)):
            with self.subTest(value=value), self.assertRaisesRegex(error, "max_length"):
                f.regex("x", max_length=value)

    def test_regex_skips_engine_when_provider_field_is_malformed_or_overlong(self):
        compiled = Mock(spec=re.Pattern)
        compiled.search.return_value = object()
        with patch("batoon.filters.re.compile", return_value=compiled):
            condition = bt.filters.regex("x", source="caption", max_length=2)
        for caption in (None, 42, False, {}, [], "xxx"):
            self.assertFalse(condition.matches(self.message(text="x", caption=caption)))
        compiled.search.assert_not_called()
        self.assertTrue(condition.matches(self.message(caption="xx")))
        compiled.search.assert_called_once_with("xx")
