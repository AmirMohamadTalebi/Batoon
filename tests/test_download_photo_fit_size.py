"""Opt-in photo variant selection under an unchanged hard download cap."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx
import batoon as bt


def photo(file_id, width, height, size=None):
    raw = {"file_id": file_id, "file_unique_id": "unique-" + file_id, "width": width, "height": height}
    if size is not None:
        raw["file_size"] = size
    return raw


class DownloadPhotoFitSizeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.sizes = {"big": 500, "medium": 90, "small": 50, "unknown": 10, "zero": 0}

        def reply(request):
            if request.method == "POST":
                file_id = json.loads(request.content)["file_id"]
                self.calls.append(("metadata", file_id))
                return httpx.Response(200, json={"ok": True, "result": {"file_path": file_id + ".bin"}})
            file_id = request.url.path.rsplit("/", 1)[-1].removesuffix(".bin")
            self.calls.append(("body", file_id))
            return httpx.Response(200, content=b"x" * self.sizes[file_id])

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(reply), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bots = (bt.Bot("synthetic", http_client=self.http),
                     bt.Bot("1:synthetic", platform="telegram", http_client=self.http))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def message(self, bot, variants=None, cls=bt.Message):
        if variants is None:
            variants = [photo("small", 100, 100, 50), photo("medium", 200, 200, 90),
                        photo("big", 500, 500, 500), photo("unknown", 600, 600)]
        return cls.from_dict(bot, {"message_id": 11, "date": 1, "chat": {"id": 42, "type": "private"},
                                   "photo": variants})

    async def test_true_selects_largest_known_variant_both_providers_real_mock_download(self):
        for i, bot in enumerate(self.bots):
            message = self.message(bot)
            self.calls.clear()
            target = self.folder / f"fit-{i}"
            result = await message.download_photo(target, max_size=100, fit_max_size=True)
            self.assertEqual(result, target)
            self.assertEqual(target.read_bytes(), b"x"*90)
            self.assertEqual(self.calls, [("metadata", "medium"), ("body", "medium")])
            self.calls.clear()
            target = self.folder / f"dimension-{i}"
            await message.download_photo(target, max_size=100, max_width=150, fit_max_size=True)
            self.assertEqual(target.read_bytes(), b"x"*50)
            self.assertEqual(self.calls, [("metadata", "small"), ("body", "small")])

    async def test_omitted_and_false_preserve_legacy_largest_selection_and_transfer_cap(self):
        for i, bot in enumerate(self.bots):
            message = self.message(bot, [photo("small", 100, 100, 50), photo("big", 500, 500, 500)])
            for j, opts in enumerate(({}, {"fit_max_size": False})):
                self.calls.clear()
                target = self.folder / f"legacy-{i}-{j}"
                with self.assertRaises(bt.FileTooLargeError):
                    await message.download_photo(target, max_size=100, **opts)
                self.assertEqual(self.calls, [("metadata", "big"), ("body", "big")])
                self.assertFalse(target.exists())

    async def test_no_match_unknown_size_invalid_flags_and_limits_do_not_request(self):
        for bot in self.bots:
            for variants in ([photo("unknown", 600, 600)], [photo("big", 500, 500, 500)], []):
                message = self.message(bot, variants)
                with self.assertRaisesRegex(ValueError, "known size"):
                    await message.download_photo(self.folder / "none", max_size=100, fit_max_size=True)
            message = self.message(bot)
            for opts, error in (
                ({"fit_max_size": True}, ValueError),
                ({"fit_max_size": True, "max_size": True}, ValueError),
                ({"fit_max_size": True, "max_size": -1}, ValueError),
                ({"fit_max_size": True, "max_size": 5.0}, ValueError),
                ({"fit_max_size": True, "max_size": "5"}, ValueError),
                ({"fit_max_size": True, "max_size": 100, "max_width": False}, TypeError),
                ({"fit_max_size": True, "max_size": 100, "max_height": 0}, ValueError),
                ({"fit_max_size": True, "max_size": 100, "max_width": 1}, ValueError),
                ({"fit_max_size": 1, "max_size": 100}, TypeError),
                ({"fit_max_size": None, "max_size": 100}, TypeError),
            ):
                with self.assertRaises(error):
                    await message.download_photo(self.folder / "invalid", **opts)
        self.assertEqual(self.calls, [])
        self.assertEqual(list(self.folder.iterdir()), [])

    async def test_reported_size_does_not_weaken_hard_cap_or_trigger_retry(self):
        self.sizes["medium"] = 101  # metadata said 90, actual is above cap
        for i, bot in enumerate(self.bots):
            message = self.message(bot)
            self.calls.clear()
            target = self.folder / f"incorrect-report-{i}"
            with self.assertRaises(bt.FileTooLargeError):
                await message.download_photo(target, max_size=100, fit_max_size=True)
            self.assertEqual(self.calls, [("metadata", "medium"), ("body", "medium")])
            self.assertFalse(target.exists())
        self.assertEqual(list(self.folder.iterdir()), [])

    async def test_known_zero_size_and_existing_tie_order(self):
        bot = self.bots[0]
        message = self.message(bot, [photo("small", 100, 100, 50), photo("zero", 10, 10, 0)])
        target = self.folder / "zero"
        self.assertEqual(await message.download_photo(target, max_size=0, fit_max_size=True), target)
        self.assertEqual(target.read_bytes(), b"")
        self.calls.clear()
        message = self.message(bot, [photo("small", 100, 100, 50), photo("medium", 100, 100, 90)])
        await message.download_photo(self.folder / "tie", max_size=100, fit_max_size=True)
        self.assertEqual(self.calls, [("metadata", "small"), ("body", "small")])

    async def test_legacy_custom_choose_photo_receives_no_new_keyword_off_path(self):
        seen = []
        class LegacyMessage(bt.Message):
            def choose_photo(self, *, max_width=None, max_height=None):
                seen.append((max_width, max_height))
                return bt.PhotoSize("small", "unique-small", 100, 100, 50)

        message = self.message(self.bots[0], cls=LegacyMessage)
        with patch.object(self.bots[0], "download_file", new=AsyncMock(return_value=self.folder/"legacy")) as download:
            await message.download_photo(self.folder/"legacy", max_size=100)
            await message.download_photo(self.folder/"legacy", max_size=100, max_width=150, fit_max_size=False)
            self.assertEqual(seen, [(None, None), (150, None)])
            self.assertEqual(download.await_count, 2)

        class InvalidSelection(bt.Message):
            def choose_photo(self, *, max_width=None, max_height=None, max_size=None):
                return bt.PhotoSize("big", "unique-big", 500, 500, 500)
        message = self.message(self.bots[0], cls=InvalidSelection)
        with self.assertRaisesRegex(ValueError, "known size"):
            await message.download_photo(self.folder/"invalid-adapter", max_size=100, fit_max_size=True)
        self.assertEqual(self.calls, [])
