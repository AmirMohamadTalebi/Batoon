"""Offline incoming media; all identifiers and metadata are synthetic."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt

IDS = {"file_id": "synthetic-reusable", "file_unique_id": "synthetic-stable"}
LARGE = 2**40 + 17


def event(**media):
    return {"update_id": 31, "message": {"message_id": 7, "chat": {"id": 42}, **media}}


class InboundMediaTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def message(self, **media):
        return bt.Update.from_dict(self.bot, event(**media)).message

    def test_audio_optional_metadata_and_large_integer(self):
        audio = self.message(audio={**IDS, "duration": 0}).audio
        self.assertEqual(audio, bt.Audio(**IDS, duration=0))
        raw = {**IDS, "duration": 6, "file_size": LARGE, "mime_type": "audio/test",
               "file_name": "private-fixture", "title": "private-fixture"}
        msg = self.message(audio=raw)
        self.assertIs(msg.raw["audio"], raw)
        self.assertEqual(msg.audio, bt.Audio(**raw))
        self.assertIs(type(msg.audio.file_size), int)
        self.assertNotIn("private-fixture", repr(msg.audio))
        self.assertNotIn(IDS["file_id"], repr(msg.audio))

    def test_document_and_video_treat_malformed_optional_metadata_as_unknown(self):
        for name, required in (("document", IDS), ("video", {**IDS, "width": 1, "height": 2, "duration": 0})):
            for size in (False, -1, "123", {"not": "a size"}):
                with self.subTest(kind=name, size_type=type(size)):
                    raw = {**required, "file_size": size, "file_name": {"not": "a filename"}, "mime_type": 73}
                    message = self.message(**{name: raw})
                    media = getattr(message, name)
                    self.assertEqual(media.file_id, IDS["file_id"])
                    self.assertIsNone(media.file_size)
                    self.assertIsNone(media.file_name)
                    self.assertIsNone(media.mime_type)
                    self.assertIs(message.raw[name], raw)
                    self.assertEqual(message.media_types, (name,))

            for size in (0, LARGE):
                raw = {**required, "file_size": size, "file_name": "  نمونه  ", "mime_type": "example/test"}
                media = getattr(self.message(**{name: raw}), name)
                self.assertEqual((media.file_size, media.file_name, media.mime_type),
                                 (size, "  نمونه  ", "example/test"))
        self.assertFalse(self.bot.mock_calls)

    async def test_unencodable_media_labels_do_not_discard_attachment(self):
        invalid = "label\ud800"
        raw = {**IDS, "duration": 3, "title": invalid, "mime_type": invalid,
               "file_name": "  نمونه 🎧.m4a  "}
        message = self.message(audio=raw)
        self.assertIsNone(message.audio.title)
        self.assertIsNone(message.audio.mime_type)
        self.assertEqual(message.audio.file_name, raw["file_name"])
        self.assertIs(message.raw["audio"], raw)
        self.assertEqual(message.raw["audio"]["title"], invalid)
        self.assertEqual(message.media_types, ("audio",))
        self.assertFalse(self.bot.mock_calls)
        await message.download_audio("example.m4a")
        self.bot.download_file.assert_awaited_once_with(IDS["file_id"], "example.m4a", max_size=None)

    def test_voice_only_documented_fields_and_keeps_provider_extras(self):
        raw = {**IDS, "duration": 4, "future": "kept"}
        msg = self.message(voice=raw)
        self.assertEqual(msg.voice, bt.Voice(**IDS))
        self.assertFalse(hasattr(msg.voice, "duration"))
        self.assertIs(msg.raw["voice"], raw)
        self.assertIsNone(msg.audio)

    def test_animation_thumbnail_optional_and_document_is_backward_compatible(self):
        base = {**IDS, "width": 32, "height": 16, "duration": 2}
        msg = self.message(animation=base)
        self.assertEqual(msg.animation, bt.Animation(**base))
        thumb = {**IDS, "width": 4, "height": 2, "file_size": LARGE}
        raw = {**base, "thumbnail": thumb, "file_size": LARGE, "file_name": "test.gif",
               "mime_type": "image/gif"}
        msg = self.message(animation=raw, document=IDS)
        self.assertIsInstance(msg.animation.thumbnail, bt.PhotoSize)
        self.assertEqual(msg.animation.thumbnail, bt.PhotoSize(**thumb))
        self.assertEqual(msg.animation.file_size, LARGE)
        self.assertEqual(msg.document, bt.Document(**IDS))
        self.assertTrue(bt.filters.animation.matches(msg))
        self.assertFalse(bt.filters.document.matches(msg))
        self.assertIs(msg.raw["animation"], raw)

    async def test_unusable_animation_marker_does_not_hide_usable_document(self):
        raw_document = {**IDS, "mime_type": "application/pdf"}
        stale_animation = {"file_id": "incomplete", "mime_type": "image/gif"}
        animation_route = AsyncMock()
        document_route = AsyncMock()
        self.app.on_message(bt.filters.animation)(animation_route)
        self.app.on_message(bt.filters.document(mime_type="application/pdf"))(document_route)

        msg = self.message(animation=stale_animation, document=raw_document)
        self.assertIsNone(msg.animation)
        self.assertEqual(msg.media_types, ("document",))
        self.assertIs(msg.raw["animation"], stale_animation)
        self.assertIs(msg.raw["document"], raw_document)
        self.assertFalse(bt.filters.animation.matches(msg))
        self.assertFalse(bt.filters.animation(mime_type="image/gif").matches(msg))
        self.assertTrue(bt.filters.document.matches(msg))
        await self.app.dispatch(event(animation=stale_animation, document=raw_document))
        animation_route.assert_not_awaited()
        document_route.assert_awaited_once()
        self.assertEqual(document_route.await_args.args[0].document.file_id, IDS["file_id"])
        self.assertFalse(self.bot.mock_calls)

        # Existing dict-presence fallback is unchanged when there is no usable
        # document competing with the raw animation marker.
        self.assertTrue(bt.filters.animation.matches(self.message(animation=stale_animation)))
        both_incomplete = self.message(animation=stale_animation, document={})
        self.assertTrue(bt.filters.animation.matches(both_incomplete))
        self.assertFalse(bt.filters.document.matches(both_incomplete))

    def test_sticker_fields_and_forward_compatibility(self):
        for kind in ("regular", "mask", "future-kind"):
            raw = {**IDS, "width": 1, "height": 2, "type": kind, "file_size": LARGE}
            msg = self.message(sticker=raw)
            self.assertEqual(msg.sticker, bt.Sticker(**raw))
            self.assertTrue(bt.filters.sticker(sticker_type=kind).matches(msg))
        self.assertIsNone(self.message(sticker={**IDS, "width": 1, "height": 2, "type": "regular"}).sticker.file_size)

    def test_absent_malformed_and_unknown_optional_keys_do_not_break_reading(self):
        for name in ("audio", "voice", "animation", "sticker"):
            for value in (None, [], {}, {"file_id": "missing-other-id"}):
                with self.subTest(name=name, value=value):
                    self.assertIsNone(getattr(self.message(**{name: value}), name))
        self.assertIsNone(self.message(audio={**IDS, "duration": True}).audio)
        self.assertIsNone(self.message(animation={**IDS, "duration": 1, "height": 1, "width": "1"}).animation)
        msg = self.message(animation={**IDS, "duration": 1, "width": 1, "height": 1,
                                      "thumbnail": {"width": 1}, "file_size": False, "file_name": 8})
        self.assertIsNone(msg.animation.thumbnail)
        self.assertIsNone(msg.animation.file_size)
        self.assertIsNone(msg.animation.file_name)

    def test_media_filter_rejects_wrong_bound_types_and_keeps_range_errors(self):
        video = bt.filters.video
        for field, key in (("size", "file_size"), ("duration", "duration"),
                           ("width", "width"), ("height", "height")):
            for bound in ("min", "max"):
                for value in (False, 0.0, "0", [], object()):
                    with self.subTest(field=field, bound=bound, kind=type(value).__name__):
                        with self.assertRaisesRegex(TypeError, f"{key} bounds must be integers"):
                            video(**{f"{bound}_{field}": value})
        with self.assertRaisesRegex(ValueError, "non-negative"):
            video(min_duration=-1)
        with self.assertRaisesRegex(ValueError, "minimum cannot exceed"):
            video(min_duration=2, max_duration=1)
        with self.assertRaisesRegex(ValueError, "photo does not support: duration"):
            bt.filters.photo(max_duration=False)

    def test_media_filter_rejects_wrong_string_options_without_echoing_values(self):
        class Poison:
            def __str__(self):
                raise AssertionError("configuration value was displayed")
            __repr__ = __str__

        for factory, field, key in (
            (bt.filters.video, "mime_type", "mime_type"),
            (bt.filters.video, "file_name", "file_name"),
            (bt.filters.video, "file_id", "file_id"),
            (bt.filters.video, "file_unique_id", "file_unique_id"),
            (bt.filters.video, "caption", "caption"),
            (bt.filters.audio, "title", "title"),
            (bt.filters.sticker, "sticker_type", "type"),
        ):
            for value in (False, 1, b"x", Poison()):
                with self.subTest(field=field, kind=type(value).__name__):
                    with self.assertRaisesRegex(TypeError, f"^{key} must be a string"):
                        factory(**{field: value})
        with self.assertRaisesRegex(ValueError, "voice does not support: file_name"):
            bt.filters.voice(file_name=42)

    def test_media_filter_preserves_zero_inclusive_bounds_and_literal_empty_options(self):
        evt = self.message(video={**IDS, "duration": 0, "file_size": 0, "file_name": "",
                                  "mime_type": "Video/Test"}, caption="")
        self.assertTrue(bt.filters.video(min_duration=0, max_duration=0, max_size=0,
                                         file_name="", caption="", mime_type="Video/Test").matches(evt))
        self.assertFalse(bt.filters.video(mime_type="video/test").matches(evt))
        self.assertFalse(bt.filters.video(caption=" ").matches(evt))
        self.assertTrue(bt.filters.video(caption=None).matches(evt))

    async def test_existing_filters_reach_typed_handlers_without_network(self):
        seen = []
        for kind in ("audio", "voice", "animation", "sticker"):
            async def handler(message, field=kind):
                media = getattr(message, field)
                seen.append((field, type(media), media.file_id, message.update_id))
            self.app.on_message(getattr(bt.filters, kind))(handler)
        self.app.on_message(bt.filters.document)(AsyncMock(side_effect=AssertionError("double dispatch")))
        await self.app.dispatch(event(audio={**IDS, "duration": 3}))
        await self.app.dispatch(event(voice=dict(IDS)))
        await self.app.dispatch(event(animation={**IDS, "width": 2, "height": 2, "duration": 1}, document=IDS))
        await self.app.dispatch(event(sticker={**IDS, "width": 2, "height": 2, "type": "mask"}))
        self.assertEqual(seen, [(n, m, IDS["file_id"], 31) for n, m in (
            ("audio", bt.Audio), ("voice", bt.Voice), ("animation", bt.Animation), ("sticker", bt.Sticker))])
        self.assertFalse(self.bot.mock_calls)
