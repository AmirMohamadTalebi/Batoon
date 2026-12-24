import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import AsyncMock

import batoon as bt


def ids(file_id):
    return {"file_id": file_id, "file_unique_id": file_id+"-unique"}


class InspectMediaTests(unittest.TestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot, {"message_id": 1, "chat":{"id": 42}, **fields})

    def test_native_all_seven_types_one_order_and_accessor_parity(self):
        message = self.message(
            photo=[{**ids("small"), "width": 10, "height": 10, "file_size": 5},
                   {**ids("best"), "width": 20, "height": 20, "file_size": 12}],
            video={**ids("video"), "width": 10, "height": 10, "duration": 1, "file_size": 13},
            document={**ids("same"), "file_size": 0},
            audio={**ids("same"), "duration": 1, "file_size": 14},
            voice={**ids("voice"), "file_size": 99},
            animation={**ids("animation"), "width": 10, "height": 10, "duration": 1, "file_size": 15},
            sticker={**ids("sticker"), "width": 10, "height": 10, "type": "regular", "file_size": 16},
        )
        result = message.inspect_media()
        self.assertEqual(tuple(item.kind for item in result), message.media_types)
        self.assertEqual(tuple(item.kind for item in result), ("photo", "video", "document", "audio", "voice", "animation", "sticker"))
        self.assertEqual(result[0].file_id, "best")
        self.assertEqual(result[2].file_id, result[3].file_id)
        self.assertEqual(result[2].file_size, 0)
        self.assertIsNone(result[4].file_size)
        for item in result:
            self.assertEqual(item.file_id, message.media_file_id(item.kind))
            self.assertEqual(item.file_unique_id, message.media_unique_id(item.kind))
            self.assertEqual(item.file_size, message.media_file_size(item.kind))
            self.assertNotIn(item.file_unique_id, repr(item))
        self.assertFalse(self.bot.mock_calls)

    def test_invalid_native_fields_and_detached_report(self):
        raw = {**ids("PRIVATE"), "file_size": True}
        message = self.message(document=raw, voice=ids("https://example.invalid/x"),
                               audio={"file_id": "audio", "duration": 1},
                               sticker={**ids("attach://x"), "width": 1, "height": 1, "type":"regular"})
        item, = message.inspect_media()
        self.assertEqual((item.kind, item.file_id, item.file_size), ("document", "PRIVATE", None))
        raw["file_id"] = "new"
        self.assertEqual(item.file_id, "PRIVATE")
        self.assertNotIn("PRIVATE", repr(item))
        self.assertEqual(self.message().inspect_media(), ())
        with self.assertRaises(FrozenInstanceError):
            item.file_size = 1
        with self.assertRaises(TypeError):
            bt.MediaAttachmentInfo()
        with self.assertRaises(TypeError):
            item.__init__()
        with self.assertRaises(TypeError):
            item.__setstate__([])

    def test_custom_typed_access_once_and_malformed_optional_metadata(self):
        calls = []

        class CustomMessage(bt.Message):
            @property
            def document(self):
                calls.append("one")
                return bt.Document("file", "PRIVATE\ud800", file_size=True)

            def _media_candidates(self):
                raise AssertionError("must not use separate inventory")

        message = CustomMessage(1, bt.Chat(42), None, {}, self.bot)
        item, = message.inspect_media()
        self.assertEqual((item.file_id, item.file_unique_id, item.file_size), ("file", None, None))
        self.assertEqual(calls, ["one"])
        self.assertFalse(self.bot.mock_calls)

    def test_unique_id_not_file_id_and_invalid_utf8_filtered(self):
        item, = self.message(document={"file_id": "id", "file_unique_id": "https://example.invalid/opaque"}).inspect_media()
        self.assertEqual(item.file_unique_id, "https://example.invalid/opaque")
        self.assertNotIn("example.invalid", repr(item))
        self.assertEqual(self.message(document={"file_id": "id", "file_unique_id": "PRIVATE\ud800"}).inspect_media(), ())
