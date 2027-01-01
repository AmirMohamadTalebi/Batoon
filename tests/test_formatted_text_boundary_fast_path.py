"""Literal scalar-boundary parity for public native join/split."""
import itertools
import unittest

from batoon import FormattedText, TextPart


class FormattedTextBoundaryFastPathTests(unittest.TestCase):
    def test_utf16_scalar_boundary_reference_for_native_fragments(self):
        for text in ("ABC", "سلام", "e\u0301", "你好", "a😀b", "🌱😀", "سلام 🌱",
                     "👩\u200d💻", "A\ufeffB"):
            encoded = text.encode("utf-16-le")
            units = len(encoded) // 2
            for start, length in itertools.product(range(-1, units+2), repeat=2):
                fragment = FormattedText(text)
                object.__setattr__(fragment, "_spans", (("bold", start, length),))
                valid = 0 <= start and 0 < length and start + length <= units
                if valid:
                    try:
                        encoded[:start*2].decode("utf-16-le")
                        encoded[start*2:(start+length)*2].decode("utf-16-le")
                    except UnicodeError:
                        valid = False
                if valid:
                    joined = FormattedText.join([FormattedText("X"), fragment], separator="")
                    self.assertEqual(joined.text, "X"+text)
                    self.assertEqual(joined.entities, [{"type":"bold", "offset":start+1, "length":length}])
                    self.assertEqual(joined.utf16_units, units+1)
                    self.assertIsNot(joined, fragment)
                else:
                    with self.assertRaisesRegex(ValueError, "valid non-overlapping fragment spans"):
                        FormattedText.join([fragment])

    def test_ordinary_long_join_split_and_native_requirement(self):
        for text in ("شرح نمونه درس برای مطالعه "*100, "Example lesson for study "*100,
                     "گیاه 🌱 نمونه "*100):
            fragment = FormattedText(TextPart.bold(text))
            joined = FormattedText.join((fragment,), separator="")
            self.assertEqual(joined.text, fragment.text)
            self.assertEqual(joined.entities, fragment.entities)
            self.assertIsNot(joined, fragment)
            pieces = joined.split(max_utf16_units=384)
            self.assertEqual("".join(piece.text for piece in pieces), fragment.text)
            self.assertEqual(sum(piece.utf16_units for piece in pieces), fragment.utf16_units)
            self.assertEqual(sum(span["length"] for piece in pieces for span in piece.entities),
                             fragment.utf16_units)
        class ExampleFormattedText(FormattedText):
            pass
        with self.assertRaisesRegex(TypeError, "native FormattedText"):
            FormattedText.join([ExampleFormattedText("example")])
        with self.assertRaisesRegex(TypeError, "native FormattedText"):
            ExampleFormattedText("example").split()


if __name__ == "__main__":
    unittest.main()
