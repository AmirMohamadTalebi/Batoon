"""Deferred offline regressions for Message.media_types."""
from pathlib import Path
import unittest
from unittest.mock import AsyncMock

import batoon as bt


def attachment(file_id="synthetic-file", **fields):
    return {"file_id": file_id, "file_unique_id": "synthetic-unique", **fields}


class MessageMediaInventoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot, {"message_id": 7, "chat": {"id": 42}, **fields})

    def test_inventory_lists_each_usable_type_in_fixed_order_without_calls(self):
        message = self.message(
            sticker=attachment(width=1, height=2, type="regular"),
            animation=attachment(width=2, height=3, duration=4),
            voice=attachment(),
            audio=attachment(duration=0),
            document=attachment(),
            video=attachment(width=4, height=5, duration=6),
            photo=[attachment("small", width=1, height=2), attachment("large", width=3, height=4)],
        )
        self.assertEqual(
            message.media_types,
            ("photo", "video", "document", "audio", "voice", "animation", "sticker"),
        )
        self.assertFalse(self.bot.mock_calls)

    async def test_unusable_fields_are_excluded_and_photo_variants_count_once(self):
        no_media = self.message(text="hello", document=attachment(" "), video=attachment(width=True))
        self.assertEqual(no_media.media_types, ())
        with self.assertRaisesRegex(ValueError, "no downloadable media"):
            await no_media.download_media("unused.bin")
        self.assertFalse(self.bot.mock_calls)

        photo = self.message(
            photo=[
                attachment(" ", width=99, height=99),
                attachment("small", width=1, height=2),
                attachment("large", width=3, height=4),
            ],
            animation=attachment(width=1, height=1, duration="not a number"),
        )
        self.assertEqual(photo.media_types, ("photo",))
        self.assertFalse(self.bot.mock_calls)
        self.bot.download_file.return_value = Path("synthetic.jpg")
        self.assertEqual(await photo.download_media("synthetic.jpg", max_size=32), Path("synthetic.jpg"))
        self.bot.download_file.assert_awaited_once_with("large", "synthetic.jpg", max_size=32)

    async def test_local_inventory_skips_malformed_references_before_selecting_photo(self):
        message = self.message(
            document=attachment("  AtTaCh://placeholder"),
            audio=attachment(duration=0),
            photo=[
                attachment("synthetic\ud800", width=99, height=99),
                attachment("attach://placeholder", width=77, height=77),
                attachment("valid", width=3, height=4),
            ],
        )
        message.raw["audio"]["file_unique_id"] = "synthetic\ud800"
        self.assertEqual(message.media_types, ("photo",))
        self.assertEqual(message.best_photo.file_id, "valid")
        self.assertIsNone(message.document)
        self.assertIsNone(message.audio)
        self.assertEqual(message.raw["photo"][0]["file_id"], "synthetic\ud800")
        self.assertFalse(self.bot.mock_calls)
        self.bot.download_file.return_value = Path("synthetic.jpg")
        await message.download_media("synthetic.jpg")
        self.bot.download_file.assert_awaited_once_with("valid", "synthetic.jpg", max_size=None)

    async def test_response_urls_are_not_downloadable_message_file_ids(self):
        rejected = "  HTTPS://example.invalid/large"
        opaque_unique = "http://example.invalid/opaque-unique"
        small = attachment("valid-small", width=3, height=4)
        small["file_unique_id"] = opaque_unique
        message = self.message(
            document=attachment("http://example.invalid/document"),
            photo=[attachment(rejected, width=99, height=99), small],
        )
        self.assertIsNone(message.document)
        self.assertEqual(message.raw["photo"][0]["file_id"], rejected)
        self.assertEqual(message.best_photo.file_id, "valid-small")
        self.assertEqual(message.best_photo.file_unique_id, opaque_unique)
        self.assertEqual(message.media_types, ("photo",))
        self.assertFalse(self.bot.mock_calls)
        destination = Path("synthetic.jpg")
        self.bot.download_file.return_value = destination
        self.assertEqual(await message.download_media(destination), destination)
        self.bot.download_file.assert_awaited_once_with("valid-small", destination, max_size=None)

    async def test_download_photo_chooses_largest_supplied_variant_within_pixel_bounds(self):
        message = self.message(photo=[
            attachment("small", width=160, height=120),
            attachment("largest", width=1280, height=720),
            attachment("medium-first", width=320, height=240),
            attachment("medium-tie", width=320, height=240),
            attachment("too-tall", width=256, height=512),
            attachment("too-wide", width=400, height=192),
        ])
        destination = Path("selected.jpg")
        self.bot.download_file.return_value = destination
        saved = await message.download_photo(destination, max_width=320, max_height=240, max_size=909)
        self.assertEqual(saved, destination)
        self.bot.download_file.assert_awaited_once_with("medium-first", destination, max_size=909)
        self.assertEqual(message.media_types, ("photo",))
        self.assertEqual(message.best_photo.file_id, "largest")

    async def test_local_photo_chooser_supports_each_bound_and_keeps_the_same_download_choice(self):
        message = self.message(photo=[
            attachment("wide", width=600, height=240),
            attachment("tall", width=240, height=610),
            attachment("square", width=320, height=320),
        ])
        self.assertEqual(message.choose_photo(), message.best_photo)
        self.assertEqual(message.choose_photo(max_width=320).file_id, "tall")
        self.assertEqual(message.choose_photo(max_height=320).file_id, "wide")
        self.assertEqual(message.choose_photo(max_width=320, max_height=320).file_id, "square")
        self.assertIsNone(message.choose_photo(max_width=100))
        self.assertIsNone(self.message().choose_photo())
        with self.assertRaisesRegex(TypeError, "max_width"):
            message.choose_photo(max_width=True)
        self.assertFalse(self.bot.mock_calls)

        destination = Path("selected.jpg")
        self.bot.download_file.return_value = destination
        self.assertEqual(await message.download_photo(destination, max_height=320), destination)
        self.bot.download_file.assert_awaited_once_with("wide", destination, max_size=None)

    def test_photo_chooser_uses_known_size_only_when_a_byte_bound_is_given(self):
        message = self.message(photo=[
            attachment("largest-unknown", width=1200, height=800),
            attachment("large", width=800, height=600, file_size=450),
            attachment("square-first", width=320, height=320, file_size=200),
            attachment("square-second", width=320, height=320, file_size=195),
            attachment("wide", width=400, height=200, file_size=140),
            attachment("zero-byte", width=160, height=120, file_size=0),
            attachment("negative-size", width=900, height=700, file_size=-1),
        ])
        self.assertEqual(message.choose_photo().file_id, "largest-unknown")
        self.assertEqual(message.choose_photo(max_size=200).file_id, "square-first")
        self.assertEqual(message.choose_photo(max_size=200, max_height=240).file_id, "wide")
        self.assertEqual(message.choose_photo(max_size=0).file_id, "zero-byte")
        self.assertIsNone(self.message(photo=[attachment(width=300, height=300)]).choose_photo(max_size=200))
        for bad, error in ((True, TypeError), (2.0, TypeError), (-1, ValueError)):
            with self.subTest(bad=bad), self.assertRaisesRegex(error, "max_size"):
                message.choose_photo(max_size=bad)
        self.assertFalse(self.bot.mock_calls)

    async def test_download_photo_out_of_range_or_invalid_bounds_do_not_use_bot(self):
        message = self.message(photo=[attachment("small", width=160, height=120)])
        for name in ("max_width", "max_height"):
            for bad, error in ((True, TypeError), (2.0, TypeError), (0, ValueError), (-1, ValueError)):
                with self.subTest(name=name, bad=bad), self.assertRaisesRegex(error, name):
                    await message.download_photo("unused.jpg", **{name: bad})
        with self.assertRaisesRegex(ValueError, "requested dimensions"):
            await message.download_photo("unused.jpg", max_height=119)
        self.assertFalse(self.bot.mock_calls)

    async def test_download_media_selects_explicit_available_kind_without_guessing(self):
        message = self.message(
            photo=[attachment("small", width=10, height=10), attachment("large", width=30, height=30)],
            document=attachment("document-id"),
        )
        self.assertEqual(message.media_types, ("photo", "document"))
        destination = Path("selected.bin")
        self.bot.download_file.return_value = destination
        for kind, file_id in (("photo", "large"), ("document", "document-id")):
            with self.subTest(kind=kind):
                result = await message.download_media(destination, kind=kind, max_size=32)
                self.assertEqual(result, destination)
                self.bot.download_file.assert_awaited_once_with(file_id, destination, max_size=32)
                self.bot.reset_mock()

    async def test_download_media_invalid_or_unavailable_kind_does_not_download(self):
        message = self.message(document=attachment("document-id"))
        for kind, error in ((True, TypeError), (["photo"], TypeError), ("Photo", ValueError),
                            ("", ValueError), ("video", ValueError)):
            with self.subTest(kind=kind), self.assertRaises(error):
                await message.download_media("unused.bin", kind=kind)
        self.assertFalse(self.bot.mock_calls)

    async def test_shared_id_still_means_separate_types_and_no_implicit_download(self):
        message = self.message(document=attachment(), animation=attachment(width=2, height=3, duration=4))
        self.assertEqual(message.media_types, ("document", "animation"))
        with self.assertRaisesRegex(ValueError, "multiple media types"):
            await message.download_media("unused.bin")
        self.assertFalse(self.bot.mock_calls)
