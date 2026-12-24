"""Deferred checks for pure argument validation before bound download adapters."""
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import batoon as bt
from test_offline_network import block_external_network


_IDS = {"file_id": "synthetic-file-id", "file_unique_id": "synthetic-unique-id"}
_ATTACHMENTS = {
    "photo": [{**_IDS, "width": 10, "height": 10}],
    "document": _IDS,
    "video": {**_IDS, "width": 10, "height": 10, "duration": 1},
    "animation": {**_IDS, "width": 10, "height": 10, "duration": 1},
    "audio": {**_IDS, "duration": 1},
    "voice": _IDS,
    "sticker": {**_IDS, "width": 10, "height": 10, "type": "regular"},
}


class BoundDownloadPreflightTests(unittest.IsolatedAsyncioTestCase):
    def message(self, bot, **attachment):
        return bt.Message.from_dict(bot, {"message_id": 9, "chat": {"id": 42}, **attachment})

    async def test_invalid_size_and_destination_never_reach_custom_adapter_for_each_kind(self):
        bot = AsyncMock(spec=bt.Bot)
        for kind, attachment in _ATTACHMENTS.items():
            message = self.message(bot, **{kind: attachment})
            actions = (getattr(message, "download_" + kind),
                       lambda destination, **kwargs: message.download_media(destination, kind=kind, **kwargs),
                       message.download_media)
            for action in actions:
                for invalid in (True, False, -1, 1.5, "4", {}):
                    with self.subTest(kind=kind, invalid_size=type(invalid)):
                        with self.assertRaisesRegex(ValueError, "max_size must be a non-negative integer"):
                            await action("synthetic.bin", max_size=invalid)
                for invalid, error in ((None, TypeError), (2, TypeError), (b"file", TypeError),
                                       ("", ValueError), ("  ", ValueError), ("private-marker\0x", ValueError)):
                    with self.subTest(kind=kind, invalid_destination=type(invalid)):
                        with self.assertRaisesRegex(error, "destination") as caught:
                            await action(invalid, max_size=0)
                        self.assertNotIn("private-marker", str(caught.exception))
                        self.assertIsNone(caught.exception.__context__)
        bot.download_file.assert_not_awaited()

    async def test_valid_relative_destination_and_none_zero_budget_pass_unchanged_without_filesystem(self):
        bot = AsyncMock(spec=bt.Bot)
        returned = Path("adapter-result")
        bot.download_file.return_value = returned
        for kind, attachment in _ATTACHMENTS.items():
            message = self.message(bot, **{kind: attachment})
            actions = (getattr(message, "download_" + kind),
                       lambda destination, **kwargs: message.download_media(destination, kind=kind, **kwargs),
                       message.download_media)
            for action in actions:
                for destination in (Path("relative/private-input.bin"), "relative/private-input.bin"):
                    for max_size in (None, 0):
                        with patch.object(Path, "absolute", side_effect=AssertionError("bound helper must not access filesystem")):
                            self.assertIs(await action(destination, max_size=max_size), returned)
                        bot.download_file.assert_awaited_once_with(_IDS["file_id"], destination, max_size=max_size)
                        args = bot.download_file.await_args.args
                        self.assertIs(args[1], destination)
                        bot.reset_mock()

    async def test_existing_media_selection_and_dimension_errors_take_precedence(self):
        bot = AsyncMock(spec=bt.Bot)
        empty = self.message(bot)
        with self.assertRaisesRegex(ValueError, "no photo"):
            await empty.download_photo(None, max_size=-1)
        with self.assertRaisesRegex(ValueError, "no downloadable media"):
            await empty.download_media(None, max_size=-1)
        with self.assertRaisesRegex(ValueError, "no downloadable media of the requested type"):
            await empty.download_media(None, kind="photo", max_size=-1)
        with self.assertRaisesRegex(ValueError, "kind must be a supported media type"):
            await empty.download_media(None, kind="bad", max_size=-1)
        with self.assertRaisesRegex(TypeError, "kind must be a media type string"):
            await empty.download_media(None, kind=False, max_size=-1)
        photo = self.message(bot, photo=_ATTACHMENTS["photo"])
        with self.assertRaisesRegex(ValueError, "requested dimensions"):
            await photo.download_photo(None, max_width=1, max_size=-1)
        with self.assertRaisesRegex(TypeError, "max_width"):
            await photo.download_photo(None, max_width=True, max_size=-1)
        multi = self.message(bot, photo=_ATTACHMENTS["photo"], document=_ATTACHMENTS["document"])
        with self.assertRaisesRegex(ValueError, "multiple media types"):
            await multi.download_media(None, max_size=-1)
        with self.assertRaisesRegex(TypeError, "destination"):
            await multi.download_media(None, kind="photo", max_size=-1)
        bot.download_file.assert_not_awaited()

    async def test_invalid_file_reference_is_rejected_before_custom_download_adapter(self):
        bot = AsyncMock(spec=bt.Bot)
        private_url = "https://example.invalid/private-resource"
        raw = self.message(bot, photo=[{**_IDS, "file_id": private_url, "width": 10, "height": 10}])
        # Ordinary inbound metadata rejects URLs before any media selection.
        self.assertIsNone(raw.best_photo)
        with self.assertRaisesRegex(ValueError, "no photo"):
            await raw.download_photo("unused.bin")
        with self.assertRaisesRegex(ValueError, "no downloadable media"):
            await raw.download_media("unused.bin")
        # A custom typed accessor can bypass the raw media-item filter. The
        # bound preflight still rejects its invalid reference before delegation.
        class CustomPhotoMessage(bt.Message):
            @property
            def best_photo(self):
                return bt.PhotoSize(private_url, _IDS["file_unique_id"], 10, 10)

        adapted = CustomPhotoMessage.from_dict(bot, {"message_id": 9, "chat": {"id": 42}})
        for action in (adapted.download_photo, adapted.download_media,
                       lambda destination: adapted.download_media(destination, kind="photo")):
            with self.assertRaisesRegex(ValueError, "file_id must be a Bale file ID, not a download URL") as caught:
                await action("unused.bin")
            self.assertNotIn("private-resource", str(caught.exception))
        bot.download_file.assert_not_awaited()

    async def test_native_download_pure_preflight_keeps_same_order_and_error_text(self):
        self.enterContext(block_external_network())
        def never_send(_):
            self.fail("Invalid native arguments must not reach network")
        http = httpx.AsyncClient(transport=httpx.MockTransport(never_send), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        bot = bt.Bot("SYNTHETIC_DOWNLOAD", http_client=http)
        with patch.object(Path, "absolute", side_effect=AssertionError("invalid pure args must precede anchoring")):
            with self.assertRaisesRegex(ValueError, "file_id must be a Bale file ID, not a download URL"):
                await bot.download_file("https://example.invalid/private-resource", None, max_size=-1)
            with self.assertRaisesRegex(TypeError, "destination must be a pathlib.Path or a string"):
                await bot.download_file(_IDS["file_id"], None, max_size=-1)
            with self.assertRaisesRegex(ValueError, "destination must be a valid, nonblank local file path"):
                await bot.download_file(_IDS["file_id"], "private-marker\0x", max_size=-1)
            with self.assertRaisesRegex(ValueError, "max_size must be a non-negative integer"):
                await bot.download_file(_IDS["file_id"], "relative.bin", max_size=True)
