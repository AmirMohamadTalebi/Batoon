"""Bounded literal composition of already formatted native text fragments."""
import unittest

import batoon as bt
from test_offline_network import block_external_network


class FormattedTextJoinTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_multilingual_sections_and_astral_separator_match_constructor(self):
        heading = bt.FormattedText(bt.TextPart.bold("سفارش 😀"))
        body = bt.FormattedText("قیمت ", bt.TextPart.underline("۱۲"), " تومان")
        footer = bt.FormattedText(bt.TextPart.code("A😀"), bt.TextPart.italic(" آماده"))
        sep = "\n😀\n"
        result = bt.FormattedText.join([heading, body, footer], separator=sep)
        expected = bt.FormattedText(
            bt.TextPart.bold("سفارش 😀"), sep, "قیمت ", bt.TextPart.underline("۱۲"), " تومان",
            sep, bt.TextPart.code("A😀"), bt.TextPart.italic(" آماده"),
        )
        self.assertEqual(result, expected)
        self.assertEqual(result.text, sep.join([heading.text, body.text, footer.text]))
        self.assertEqual(result.utf16_units, len(result.text.encode("utf-16-le")) // 2)
        for entity in result.entities:
            start, length = entity["offset"], entity["length"]
            fragment = result.text.encode("utf-16-le")[2 * start:2 * (start + length)].decode("utf-16-le")
            self.assertIn(fragment, ("سفارش 😀", "۱۲", "A😀", " آماده"))
        self.assertNotIn(sep, repr(result))

    def test_empty_separator_adjacent_spans_and_plain_literal(self):
        first = bt.FormattedText(bt.TextPart.bold("A"), bt.TextPart.bold("B"))
        second = bt.FormattedText(bt.TextPart.bold("😀"), "<literal> ")
        merged = bt.FormattedText.join((first, second), separator="")
        self.assertEqual(merged.entities, [
            {"type": "bold", "offset": 0, "length": 1},
            {"type": "bold", "offset": 1, "length": 1},
            {"type": "bold", "offset": 2, "length": 2},
        ])
        self.assertEqual(merged.text, "AB😀<literal> ")
        self.assertEqual(bt.FormattedText.join([first]), first)
        self.assertIsNot(bt.FormattedText.join([first]), first)
        original = merged.entities
        original[0]["offset"] = 99
        self.assertEqual(merged.entities[0]["offset"], 0)
        self.assertEqual(first.entities[0]["offset"], 0)

    def test_fragment_limit_and_combined_text_and_entity_budgets(self):
        join = bt.FormattedText.join
        part = bt.FormattedText("x")
        self.assertEqual(join([part] * 256, separator="").utf16_units, 256)
        for invalid in ([], [part] * 257):
            with self.assertRaises(ValueError):
                join(invalid)
        large = bt.FormattedText("😀" * 2048)
        self.assertEqual(join([large], separator="unused").utf16_units, 4096)
        with self.assertRaises(ValueError):
            join([large, part], separator="")
        self.assertEqual(join([part, part], separator="😀", max_utf16_units=4).utf16_units, 4)
        with self.assertRaises(ValueError):
            join([part, part], separator="😀", max_utf16_units=3)
        fifty = bt.FormattedText(*[bt.TextPart.strikethrough("x")] * 50)
        self.assertEqual(len(join([fifty, fifty], separator="").entities), 100)
        with self.assertRaises(ValueError):
            join([fifty, fifty, bt.FormattedText(bt.TextPart.bold("x"))], separator="")

    def test_ordinary_invalid_argument_types_and_values(self):
        part = bt.FormattedText("x")
        for invalid in (part, ["x"], {"section": part}):
            with self.assertRaises(TypeError):
                bt.FormattedText.join(invalid)
        with self.assertRaises(TypeError):
            bt.FormattedText.join([part], separator=None)
        with self.assertRaises(ValueError):
            bt.FormattedText.join([part], separator="\ud800")
        with self.assertRaises(TypeError):
            bt.FormattedText.join([part], max_utf16_units=True)
        with self.assertRaises(ValueError):
            bt.FormattedText.join([part], max_utf16_units=0)
