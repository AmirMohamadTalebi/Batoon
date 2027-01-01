"""Pure literal previews with clipped UTF-16 spans and unstyled endings."""
from itertools import product
import unittest

import batoon as bt
from test_offline_network import block_external_network


class FormattedTextTruncateTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_crossing_style_and_suffix_never_styled(self):
        source=bt.FormattedText(bt.TextPart.bold("A😀BC"),"D")
        preview=source.truncate(max_utf16_units=4)
        self.assertEqual(preview.text,"A😀…")
        self.assertEqual(preview.utf16_units,4)
        self.assertEqual(preview.entities,[{"type":"bold","offset":0,"length":3}])
        self.assertEqual(source.entities,[{"type":"bold","offset":0,"length":5}])
        self.assertNotIn("…",repr(preview))
        self.assertEqual(source.truncate(max_utf16_units=3,suffix="😀").text,"A😀")
        self.assertEqual(source.truncate(max_utf16_units=3,suffix="😀").entities,
                         [{"type":"bold","offset":0,"length":1}])
        self.assertEqual(source.truncate(max_utf16_units=3,suffix="").text,"A😀")
        self.assertEqual(source.truncate(max_utf16_units=3,suffix="").entities,
                         [{"type":"bold","offset":0,"length":3}])
        self.assertEqual(source.truncate(max_utf16_units=1).text,"…")
        self.assertEqual(source.truncate(max_utf16_units=1).entities,[])

    def test_plain_suffix_and_adjacent_distinct_styles(self):
        source=bt.FormattedText(bt.TextPart.bold("آ"),bt.TextPart.bold("ب😀"),
                                 bt.TextPart.code("<literal>")," end")
        all_title=source.truncate(max_utf16_units=5,suffix="!")
        self.assertEqual(all_title.text,"آب😀!")
        self.assertEqual(all_title.entities,[
            {"type":"bold","offset":0,"length":1},
            {"type":"bold","offset":1,"length":3}])
        partly_code=source.truncate(max_utf16_units=8,suffix="!")
        self.assertEqual(partly_code.text,"آب😀<li!")
        self.assertEqual(partly_code.entities[-1],{"type":"code","offset":4,"length":3})
        copy=source.truncate(max_utf16_units=100,suffix="unused")
        self.assertEqual(copy,source)
        self.assertIsNot(copy,source)
        detached=partly_code.entities
        detached[0]["length"]=99
        self.assertEqual(partly_code.entities[0]["length"],1)

    def test_explicit_empty_blank_and_invalid_budgets(self):
        source=bt.FormattedText("   a",bt.TextPart.bold("b"))
        for args in (dict(max_utf16_units=1,suffix=""),dict(max_utf16_units=1,suffix=" "),
                     dict(max_utf16_units=3,suffix=""),dict(max_utf16_units=5,max_chars=0,suffix=""),
                     dict(max_utf16_units=5,max_utf8_bytes=0,suffix="")):
            with self.assertRaises(ValueError):
                source.truncate(**args)
        for args in (dict(max_utf16_units=0),dict(max_utf16_units=4097),
                     dict(max_utf16_units=True),dict(max_utf16_units="3"),
                     dict(max_utf16_units=5,max_chars=-1),dict(max_utf16_units=5,max_chars=True),
                     dict(max_utf16_units=5,max_utf8_bytes=False),dict(max_utf16_units=5,max_utf8_bytes=-1),
                     dict(max_utf16_units=5,suffix=None),dict(max_utf16_units=5,suffix="\ud800"),
                     dict(max_utf16_units=8,suffix="x"*4097)):
            with self.assertRaises((ValueError,TypeError)):
                source.truncate(**args)
        with self.assertRaises(ValueError):
            bt.FormattedText("abcd").truncate(max_utf16_units=1,suffix="😀")
        # A suffix that cannot fit the budget need not be appended if source fits;
        # it must still be valid individually.
        self.assertEqual(bt.FormattedText("a").truncate(max_utf16_units=1,suffix="😀").text,"a")

    def test_native_capacity_and_all_distinct_spans(self):
        source=bt.FormattedText(*[bt.TextPart.underline("x")]*100)
        preview=source.truncate(max_utf16_units=50)
        self.assertEqual(preview.text,"x"*49+"…")
        self.assertEqual(preview.entities,[{"type":"underline","offset":i,"length":1}
                                           for i in range(49)])
        self.assertEqual(source.truncate(max_utf16_units=100).entities,source.entities)
        big=bt.FormattedText(bt.TextPart.italic("😀"*2048))
        same=big.truncate(max_utf16_units=4096)
        self.assertEqual(same,big)
        small=big.truncate(max_utf16_units=4095)
        self.assertEqual(small.utf16_units,4095)
        self.assertEqual(small.text,"😀"*2047+"…")
        self.assertEqual(small.entities,[{"type":"italic","offset":0,"length":4094}])

    def test_exact_plain_preview_parity_and_independent_style_oracle(self):
        for chars in product(("A","آ","😀"," "),repeat=3):
            text="".join(chars)
            if not text.strip():
                continue
            source=bt.FormattedText(bt.TextPart.bold(text[:2]),bt.TextPart.code(text[2:]))
            before=source.entities
            for c,b,u,end in product((None,1,3),(None,0,5,8),(1,2,4),("", "…","😀","! ")):
                options=dict(max_chars=c,max_utf8_bytes=b,max_utf16_units=u,suffix=end)
                try:
                    expected=bt.truncate_text(text,max_chars=4096 if c is None else c,
                                               max_utf8_bytes=b,max_utf16_units=u,suffix=end)
                except ValueError:
                    with self.assertRaises(ValueError):
                        source.truncate(**options)
                    continue
                if not expected.strip():
                    with self.assertRaises(ValueError):
                        source.truncate(**options)
                    continue
                preview=source.truncate(**options)
                self.assertEqual(preview.text,expected)
                self.assertEqual(preview.utf16_units,len(expected.encode("utf-16-le"))//2)
                prefix=expected if expected==text or not end else expected[:-len(end)]
                prefix_units=len(prefix.encode("utf-16-le"))//2
                # Per-unit independent style identity reconstruction.
                expected_spans=[]
                for entity in before:
                    kept=[i for i in range(entity["offset"],entity["offset"]+entity["length"])
                          if i<prefix_units]
                    if kept:
                        expected_spans.append({"type":entity["type"],"offset":kept[0],
                                               "length":len(kept)})
                self.assertEqual(preview.entities,expected_spans)
                self.assertTrue(all(e["offset"]+e["length"]<=prefix_units for e in preview.entities))
                self.assertEqual(source.entities,before)

    def test_plain_literal_suffix_not_markup_and_no_grapheme_claim(self):
        source=bt.FormattedText(bt.TextPart.bold("a\u0301B"),"!")
        # Scalar-aligned cut may separate a combining mark, by design.
        output=source.truncate(max_utf16_units=2,suffix="*")
        self.assertEqual(output.text,"a*")
        self.assertEqual(output.entities,[{"type":"bold","offset":0,"length":1}])
        self.assertEqual(source.truncate(max_utf16_units=3,suffix="<>").text,"a<>")


if __name__ == "__main__":
    unittest.main()
