"""Native literal sections preserve UTF-16 styles across scalar-aligned cuts."""
from functools import lru_cache
from itertools import product
import unittest
from unittest.mock import patch

import batoon as bt
from batoon import text_chunks, text_send_batch
from test_offline_network import block_external_network


class FormattedTextSplitTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def assert_preserved(self, original, pieces, *, max_utf16_units, max_chars=None, max_utf8_bytes=None):
        self.assertTrue(1 <= len(pieces) <= 64)
        self.assertEqual("".join(piece.text for piece in pieces), original.text)
        expected = [None] * original.utf16_units
        for index, span in enumerate(original.entities):
            start, length = span["offset"], span["length"]
            # Record full source span identity, not just style, to detect
            # inadvertent adjacent-span merging or extension.
            expected[start:start+length] = [(index, span["type"])] * length
        base = 0
        for piece in pieces:
            self.assertIs(type(piece), bt.FormattedText)
            self.assertIsNot(piece, original)
            self.assertTrue(piece.text.strip())
            self.assertTrue(bt.measure_text(piece.text).fits(
                max_codepoints=max_chars, max_utf8_bytes=max_utf8_bytes,
                max_utf16_units=max_utf16_units))
            self.assertEqual(piece.utf16_units, len(piece.text.encode("utf-16-le")) // 2)
            wanted = []
            cut = expected[base:base+piece.utf16_units]
            i = 0
            while i < len(cut):
                marker = cut[i]
                j = i + 1
                while j < len(cut) and cut[j] == marker:
                    j += 1
                if marker is not None:
                    wanted.append({"type": marker[1], "offset": i, "length": j-i})
                i = j
            self.assertEqual(piece.entities, wanted)
            data = piece.text.encode("utf-16-le")
            for span in piece.entities:
                start, length = span["offset"], span["length"]
                self.assertTrue(data[start*2:(start+length)*2].decode("utf-16-le"))
            base += piece.utf16_units

    def test_crossing_span_and_literal_text(self):
        source = bt.FormattedText(bt.TextPart.bold("A😀BC"), "D")
        sections = source.split(max_utf16_units=3)
        self.assertEqual(tuple(p.text for p in sections), ("A😀", "BCD"))
        self.assertEqual(sections[0].entities, [{"type": "bold", "offset": 0, "length": 3}])
        self.assertEqual(sections[1].entities, [{"type": "bold", "offset": 0, "length": 2}])
        self.assert_preserved(source, sections, max_utf16_units=3)
        detached = sections[0].entities
        detached[0]["length"] = 99
        self.assertEqual(sections[0].entities[0]["length"], 3)
        self.assertEqual(source.entities[0]["length"], 5)
        self.assertEqual("".join(p.text for p in sections), source.text)

    def test_preferred_boundaries_and_distinct_adjacent_styles(self):
        source = bt.FormattedText("A", bt.TextPart.italic("ی😀"),
            bt.TextPart.italic("Z\n"), bt.TextPart.code("<x> *"), "  پایان")
        for limits in (dict(max_utf16_units=5), dict(max_utf16_units=12, max_chars=4),
                       dict(max_utf16_units=10, max_utf8_bytes=8)):
            sections = source.split(**limits)
            expected = bt.split_text(source.text, max_chars=limits.get("max_chars",4096),
                max_utf8_bytes=limits.get("max_utf8_bytes"), max_utf16_units=limits["max_utf16_units"])
            if all(part.strip() for part in expected):
                self.assertEqual(tuple(p.text for p in sections), expected)
            self.assert_preserved(source, sections, **limits)
        adjacent = bt.FormattedText(bt.TextPart.bold("A"), bt.TextPart.bold("B😀"))
        self.assertEqual(adjacent.split(max_utf16_units=4)[0].entities, adjacent.entities)

    def test_whitespace_and_capacity_fallback_preserve_spans(self):
        source = bt.FormattedText(bt.TextPart.underline("abc\n"))
        self.assertEqual(bt.split_text(source.text, max_chars=3)[-1], "\n")
        sections = source.split(max_utf16_units=3)
        self.assertEqual(tuple(p.text for p in sections), ("ab", "c\n"))
        self.assert_preserved(source, sections, max_utf16_units=3)
        text = ("item: " + "x" * 44 + "\n") * 65
        source = bt.FormattedText(bt.TextPart.strikethrough(text))
        self.assertEqual(len(bt.split_text(text, max_chars=100)), 65)
        sections = source.split(max_utf16_units=100)
        self.assertEqual(len(sections), 34)
        self.assert_preserved(source, sections, max_utf16_units=100)
        boundary = bt.FormattedText(bt.TextPart.bold("a"*64)).split(max_utf16_units=1)
        self.assertEqual(len(boundary), 64)

    def test_default_and_limits_errors(self):
        source = bt.FormattedText(bt.TextPart.code("😀"*2048))
        sections = source.split()
        self.assertEqual(tuple(p.utf16_units for p in sections), (1024,)*4)
        self.assert_preserved(source, sections, max_utf16_units=1024)
        for options in (dict(max_utf16_units=0), dict(max_utf16_units=True),
                        dict(max_utf16_units=4097), dict(max_utf16_units=1),
                        dict(max_chars=0), dict(max_utf8_bytes=False),
                        dict(max_utf8_bytes=3), dict(max_chars="2")):
            with self.assertRaises((ValueError, TypeError)):
                source.split(**options)
        for source, options in ((bt.FormattedText("x"*65), dict(max_utf16_units=1)),
                                (bt.FormattedText("a" + " "*10 + "b"), dict(max_utf16_units=5)),
                                (bt.FormattedText("a  "), dict(max_utf16_units=2))):
            with self.assertRaises(ValueError):
                source.split(**options)

    def test_local_fallback_alias_keeps_original_native_batch_seam(self):
        self.assertIs(text_send_batch._nonblank_partition, text_chunks._nonblank_partition)
        self.assertEqual(text_send_batch._MAX_PARTS, text_chunks._MAX_NONBLANK_PARTS)
        with patch("batoon.formatted_text._nonblank_partition", side_effect=AssertionError):
            self.assertEqual(bt.FormattedText("abcd").split(max_utf16_units=2)[1].text, "cd")

    def test_small_exhaustive_nonblank_feasibility_and_spans(self):
        for chars in product(("a","آ","😀"," "), repeat=4):
            text = "".join(chars)
            if not text.strip():
                continue
            source = bt.FormattedText(bt.TextPart.bold(text[:2]), bt.TextPart.italic(text[2:]))
            for c,b,u in ((2,6,3),(3,8,4),(4,5,4)):
                @lru_cache(None)
                def possible(start):
                    if start == len(text):
                        return True
                    for end in range(start+1,min(len(text),start+c)+1):
                        part = text[start:end]
                        if (part.strip() and len(part.encode("utf-8")) <= b
                                and len(part.encode("utf-16-le"))//2 <= u
                                and possible(end)):
                            return True
                    return False
                limits = dict(max_chars=c,max_utf8_bytes=b,max_utf16_units=u)
                if possible(0):
                    self.assert_preserved(source,source.split(**limits),**limits)
                else:
                    with self.assertRaises(ValueError):
                        source.split(**limits)


if __name__ == "__main__":
    unittest.main()
