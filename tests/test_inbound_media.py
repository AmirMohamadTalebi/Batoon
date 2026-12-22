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
