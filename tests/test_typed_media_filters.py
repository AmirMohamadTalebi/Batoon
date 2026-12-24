"""Deferred offline regressions for opt-in typed incoming media filters."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


IDS = {"file_id": "SYNTHETIC_MEDIA", "file_unique_id": "SYNTHETIC_UNIQUE"}
VALID = {
    "photo": {**IDS, "width": 10, "height": 20},
    "video": {**IDS, "width": 10, "height": 20, "duration": 3},
    "document": {**IDS, "mime_type": "application/pdf", "file_size": 30},
    "audio": {**IDS, "duration": 3},
    "voice": dict(IDS),
    "animation": {**IDS, "width": 10, "height": 20, "duration": 3},
    "sticker": {**IDS, "width": 10, "height": 20, "type": "regular"},
}


def event(**media):
    return {"update_id": 41, "message": {"message_id": 71, "chat": {"id": 82}, **media}}


class TypedMediaFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def message(self, **media):
        return bt.Message.from_dict(self.bot, event(**media)["message"])

    def test_all_supported_types_and_default_presence_semantics(self):
        for kind, fields in VALID.items():
            factory = getattr(bt.filters, kind)
            raw = dict(fields)
            value = [raw] if kind == "photo" else raw
            msg = self.message(**{kind: value})
            self.assertTrue(factory.matches(msg))
            self.assertTrue(factory(require_typed=False).matches(msg))
            self.assertTrue(factory(require_typed=True).matches(msg))
            self.assertIs(msg.raw[kind], value)
            incomplete = {"file_id": "SYNTHETIC_ONLY"}
            val = [incomplete] if kind == "photo" else incomplete
            malformed = self.message(**{kind: val})
            # Photo has always required validated variant metadata.
            self.assertEqual(factory.matches(malformed), kind != "photo")
            self.assertEqual(factory(require_typed=False).matches(malformed), kind != "photo")
            self.assertFalse(factory(require_typed=True).matches(malformed))
            self.assertIs(malformed.raw[kind], val)
            self.assertFalse(factory(require_typed=True).matches(self.message()))
        self.assertEqual(self.bot.mock_calls, [])

    def test_invalid_file_reference_and_metadata_never_pass_typed_gate(self):
        for kind, fields in VALID.items():
            for file_id in (None, "", " ", 13, "attach://file", "https://example.invalid/a", "\ud800"):
                raw = {**fields, "file_id": file_id}
                value = [raw] if kind == "photo" else raw
                msg = self.message(**{kind: value})
                factory = getattr(bt.filters, kind)
                self.assertFalse(factory(require_typed=True).matches(msg))
                self.assertIs(msg.raw[kind], value)
            raw = {**fields, "file_unique_id": ""}
            value = [raw] if kind == "photo" else raw
            self.assertFalse(getattr(bt.filters, kind)(require_typed=True).matches(self.message(**{kind: value})))
        for kind, field in (("video", "duration"), ("animation", "width"), ("audio", "duration"),
                            ("sticker", "height"), ("photo", "width")):
            raw = {**VALID[kind], field: False}
            value = [raw] if kind == "photo" else raw
            self.assertFalse(getattr(bt.filters, kind)(require_typed=True).matches(self.message(**{kind: value})))
        self.assertEqual(self.bot.mock_calls, [])

    def test_metadata_bounds_and_caption_still_apply_to_selected_type(self):
        factory = bt.filters.document
        rule = factory(require_typed=True, mime_type="application/pdf", max_size=30, caption="receipt")
        self.assertTrue(rule.matches(self.message(document=VALID["document"], caption="receipt")))
        self.assertFalse(rule.matches(self.message(document=VALID["document"], caption="wrong")))
        self.assertFalse(rule.matches(self.message(document={**VALID["document"], "file_size": 31}, caption="receipt")))
        self.assertFalse(rule.matches(self.message(document={**VALID["document"], "mime_type": "text/plain"}, caption="receipt")))
        incomplete = {"mime_type": "application/pdf", "file_size": 30}
        msg = self.message(document=incomplete, caption="receipt")
        self.assertTrue(factory(mime_type="application/pdf", max_size=30, caption="receipt").matches(msg))
        self.assertFalse(rule.matches(msg))
        self.assertIsNone(msg.document)

    def test_photo_largest_valid_variant_selection_preserved(self):
        small = {**VALID["photo"], "file_size": 10}
        large = {**VALID["photo"], "width": 40, "height": 40, "file_size": 50}
        broken = {"file_id": "incomplete", "width": 500, "height": 500}
        msg = self.message(photo=[small, broken, large])
        self.assertTrue(bt.filters.photo(require_typed=True, min_width=40).matches(msg))
        self.assertFalse(bt.filters.photo(require_typed=True, max_size=20).matches(msg))
        self.assertEqual(msg.best_photo.width, 40)

    def test_animation_document_arbitration_unchanged(self):
        animation, document = bt.filters.animation, bt.filters.document
        both = self.message(animation=VALID["animation"], document=VALID["document"])
        self.assertTrue(animation(require_typed=True).matches(both))
        self.assertFalse(document(require_typed=True).matches(both))
        self.assertIsNotNone(both.document)
        incomplete_animation = self.message(animation={}, document=VALID["document"])
        self.assertFalse(animation(require_typed=True).matches(incomplete_animation))
        self.assertTrue(document(require_typed=True).matches(incomplete_animation))
        incomplete_both = self.message(animation={}, document={})
        self.assertTrue(animation.matches(incomplete_both))
        self.assertFalse(animation(require_typed=True).matches(incomplete_both))
        self.assertFalse(document(require_typed=True).matches(incomplete_both))

    async def test_routing_skips_incomplete_attachment_and_keeps_fallback(self):
        handler, fallback = AsyncMock(), AsyncMock()
        self.app.on_message(bt.filters.document(require_typed=True, mime_type="application/pdf"))(handler)
        self.app.on_message(fallback)
        await self.app.dispatch(event(document={"mime_type": "application/pdf"}))
        handler.assert_not_called()
        fallback.assert_awaited_once()
        await self.app.dispatch(event(document=VALID["document"]))
        handler.assert_awaited_once()
        self.assertEqual(handler.await_args.args[0].document.file_id, IDS["file_id"])
        self.assertEqual(fallback.await_count, 1)
        self.assertEqual(self.bot.mock_calls, [])

    def test_option_requires_exact_boolean(self):
        class Poison:
            def __repr__(self):
                raise AssertionError("raw config must not be echoed")
        for kind in VALID:
            for malformed in (None, 0, 1, "", [], Poison()):
                with self.assertRaisesRegex(TypeError, "^Media filter require_typed must be a boolean"):
                    getattr(bt.filters, kind)(require_typed=malformed)


if __name__ == "__main__":
    unittest.main()
