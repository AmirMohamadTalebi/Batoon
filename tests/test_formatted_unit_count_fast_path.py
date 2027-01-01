"""Exact ordinary formatted text unit counting through public constructors."""
import itertools
import unittest

from batoon import FormattedText, TextPart, measure_text


class FormattedUnitCountFastPathTests(unittest.TestCase):
    def test_literal_fragments_and_offsets_match_reference_metrics(self):
        fragments = (
            "A", "Hello", "سلام", "اِ", "🌱", "📚 درس", "e\u0301", "你好",
            "🚀\u200d✨", "\ufeff", " ", "\n", "قیمت: ۱۰۰", "150", "گروه‌ها",
        )
        for first, second, style in itertools.product(
            fragments, fragments, ("bold", "italic", "underline", "strikethrough", "code"),
        ):
            expected_offset = measure_text(first).utf16_units
            expected_size = measure_text(second).utf16_units
            formatted = FormattedText(first, TextPart(second, style=style), "OK")
            self.assertEqual(formatted.text, first + second + "OK")
            self.assertEqual(formatted.utf16_units, expected_offset + expected_size + 2)
            self.assertEqual(formatted.entities, [
                {"type": style, "offset": expected_offset, "length": expected_size},
            ])

    def test_public_errors_and_validation_precedence_unchanged(self):
        for text, style, message in (
            ("", "bold", "Styled text parts must not be empty."),
            ("x" * 4097, None, "Formatted text part exceeds its UTF-16 unit limit."),
            ("🌱" * 2049, None, "Formatted text part exceeds its UTF-16 unit limit."),
            ("\ud800", None, "measure_text() requires valid UTF-8 text."),
            ("\ud800", "unsupported", "Unsupported formatted text style."),
            ("x" * 4096 + "\ud800", None, "Formatted text part exceeds its UTF-16 unit limit."),
        ):
            with self.subTest(style=style, message=message):
                with self.assertRaises(ValueError) as caught:
                    TextPart(text, style=style)
                self.assertEqual(str(caught.exception), message)
                self.assertIsNone(caught.exception.__context__)
            if style is None:
                with self.assertRaises(ValueError) as caught:
                    FormattedText(text)
                self.assertEqual(str(caught.exception), message)
        for valid in ("ی" * 4096, "🌱" * 2048, "x" * 4096):
            self.assertEqual(FormattedText(TextPart.bold(valid)).utf16_units, 4096)


if __name__ == "__main__":
    unittest.main()
