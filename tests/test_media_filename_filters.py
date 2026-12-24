"""Deferred offline regressions for literal reported media filename patterns."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


IDS = {"file_id": "SYNTHETIC_MEDIA", "file_unique_id": "SYNTHETIC_UNIQUE"}
VALID = {
    "document": IDS,
    "audio": {**IDS, "duration": 3},
    "video": {**IDS, "width": 10, "height": 20, "duration": 3},
    "animation": {**IDS, "width": 10, "height": 20, "duration": 3},
}


def event(**fields):
    return {"update_id": 41, "message": {"message_id": 71, "chat": {"id": 82}, **fields}}


class MediaFilenameFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot, event(**fields)["message"])

    def test_literal_suffix_and_optional_casefold_for_supported_media(self):
        f = bt.filters
        for kind, fields in VALID.items():
            raw = {**fields, "file_name": "گزارش.PDF"}
            msg = self.message(**{kind: raw})
            factory = getattr(f, kind)
            self.assertTrue(factory(file_name="گزارش.PDF").matches(msg))
            self.assertFalse(factory(file_name="گزارش.pdf").matches(msg))
            self.assertFalse(factory(file_name_ends_with=".pdf").matches(msg))
            self.assertTrue(factory(file_name_ends_with=".PDF").matches(msg))
            self.assertTrue(factory(file_name_ends_with=".pdf", ignore_file_name_case=True, require_typed=True).matches(msg))
            self.assertTrue(factory(file_name="گزارش.pdf", ignore_file_name_case=True).matches(msg))
            self.assertTrue(factory(file_name="گزارش.pdf", file_name_ends_with=".PDF",
                                    ignore_file_name_case=True).matches(msg))
            self.assertFalse(factory(file_name="دیگر.pdf", file_name_ends_with=".PDF",
                                     ignore_file_name_case=True).matches(msg))
            self.assertFalse(factory(file_name="گزارش.PDF", file_name_ends_with=".zip").matches(msg))
            self.assertIs(msg.raw[kind], raw)
        self.assertEqual(self.bot.mock_calls, [])

    def test_literal_compound_suffix_no_path_trim_or_dot_inference(self):
        f = bt.filters
        cases = (
            ("folder/گزارش.tar.gz", ".tar.gz", True),
            ("folder\\گزارش.tar.gz", ".tar.gz", True),
            ("file.pdf ", ".pdf", False),
            ("file.pdf.exe", ".pdf", False),
            ("filepdf", "pdf", True),
            ("filepdf", ".pdf", False),
            ("", "", True),
            ("filename", "", True),
        )
        for filename, suffix, expected in cases:
            self.assertEqual(f.document(file_name_ends_with=suffix).matches(
                self.message(document={**IDS, "file_name": filename}),
            ), expected)
        self.assertTrue(f.document(file_name_ends_with="STRASSE.PDF", ignore_file_name_case=True).matches(
            self.message(document={**IDS, "file_name": "prefix-Straße.pdf"}),
        ))

    def test_new_patterns_require_bounded_valid_filename_but_legacy_equality_unchanged(self):
        f = bt.filters
        invalid = "PRIVATE-MARKER\ud800"
        msg = self.message(document={**IDS, "file_name": invalid})
        self.assertTrue(f.document(file_name=invalid).matches(msg))
        self.assertFalse(f.document(file_name_ends_with="").matches(msg))
        self.assertIsNone(msg.document.file_name)
        for missing in (None, {}, [], 7, b"file.pdf", "x" * 4097):
            msg = self.message(document={**IDS, "file_name": missing})
            self.assertFalse(f.document(file_name_ends_with="").matches(msg))
            self.assertFalse(f.document(file_name="7", ignore_file_name_case=True).matches(msg))
        self.assertFalse(f.document(file_name_ends_with="").matches(self.message(document=IDS)))
        limit = "😀" * 4096
        self.assertTrue(f.document(file_name_ends_with=limit).matches(
            self.message(document={**IDS, "file_name": limit}),
        ))
        self.assertEqual(self.bot.mock_calls, [])

    def test_new_options_validation_and_unsupported_types(self):
        f = bt.filters
        class StrSubclass(str):
            pass
        for bad in (1, True, [], StrSubclass(".pdf")):
            with self.assertRaisesRegex(TypeError, "^Filename patterns must be plain strings"):
                f.document(file_name_ends_with=bad)
        for bad in ("PRIVATE-MARKER\ud800", "x" * 4097):
            with self.assertRaises(ValueError) as caught:
                f.document(file_name_ends_with=bad)
            self.assertNotIn("PRIVATE-MARKER", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
        with self.assertRaises(ValueError):
            f.document(file_name="PRIVATE-MARKER\ud800", ignore_file_name_case=True)
        for invalid in (None, 0, 1, "", []):
            with self.assertRaisesRegex(TypeError, "ignore_file_name_case must be a boolean"):
                f.document(ignore_file_name_case=invalid)
        with self.assertRaisesRegex(ValueError, "requires a filename condition"):
            f.document(ignore_file_name_case=True)
        for factory in (f.photo, f.voice, f.sticker):
            for options in ({"file_name_ends_with": ".pdf"}, {"ignore_file_name_case": True}):
                with self.assertRaisesRegex(ValueError, "does not support: file_name"):
                    factory(**options)
            factory(ignore_file_name_case=False)

    def test_require_typed_and_animation_arbitration_remain_separate(self):
        f = bt.filters
        incomplete = self.message(document={"file_name": "receipt.PDF"})
        self.assertTrue(f.document(file_name_ends_with=".pdf", ignore_file_name_case=True).matches(incomplete))
        self.assertFalse(f.document(file_name_ends_with=".pdf", ignore_file_name_case=True,
                                    require_typed=True).matches(incomplete))
        both = self.message(document={**IDS, "file_name": "receipt.pdf"},
                            animation={**VALID["animation"], "file_name": "graphic.gif"})
        self.assertFalse(f.document(file_name_ends_with=".pdf", require_typed=True).matches(both))
        self.assertTrue(f.animation(file_name_ends_with=".gif", require_typed=True).matches(both))
        stale_animation = self.message(document={**IDS, "file_name": "receipt.pdf"},
                                       animation={"file_name": "incomplete.gif"})
        self.assertTrue(f.document(file_name_ends_with=".pdf", require_typed=True).matches(stale_animation))
        self.assertFalse(f.animation(file_name_ends_with=".gif", require_typed=True).matches(stale_animation))

    async def test_reported_pdf_suffix_route_and_fallback_without_download(self):
        f = bt.filters
        receipts, fallback = AsyncMock(), AsyncMock()
        self.app.on_message(f.document(file_name_ends_with=".pdf", ignore_file_name_case=True,
                                       require_typed=True, max_size=30))(receipts)
        self.app.on_message(fallback)
        for raw in (
            {**IDS, "file_name": "receipt.pdf.exe", "file_size": 30},
            {**IDS, "file_name": "receipt.PDF", "file_size": 31},
            {"file_name": "receipt.pdf", "file_size": 15},
            {**IDS, "file_size": 15},
        ):
            await self.app.dispatch(event(document=raw))
        receipts.assert_not_called()
        self.assertEqual(fallback.await_count, 4)
        await self.app.dispatch(event(document={**IDS, "file_name": "receipt.PDF", "file_size": 30}))
        receipts.assert_awaited_once()
        self.assertEqual(receipts.await_args.args[0].document.file_name, "receipt.PDF")
        self.assertEqual(fallback.await_count, 4)
        self.assertEqual(self.bot.mock_calls, [])


if __name__ == "__main__":
    unittest.main()
