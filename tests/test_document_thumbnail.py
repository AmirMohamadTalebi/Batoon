"""Offline document preview metadata from both documented providers."""
from dataclasses import asdict, FrozenInstanceError
import inspect
import json
from pathlib import Path
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt
from test_offline_network import block_external_network


IDS = {"file_id": "synthetic-document", "file_unique_id": "synthetic-stable"}
PREVIEW = {"file_id": "synthetic-preview", "file_unique_id": "synthetic-preview-stable",
           "width": 64, "height": 32, "file_size": 2**40 + 9}


def message(document):
    return {"message_id": 9, "date": 100, "chat": {"id": 42, "type": "private"}, "document": document}


class DocumentThumbnailTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())

    def test_document_model_unchanged_and_preview_snapshot_immutable(self):
        bot = AsyncMock(spec=bt.Bot)
        original = bt.Document("file", "stable", "a.pdf", "application/pdf", 123)
        raw = dict(asdict(original), thumbnail=PREVIEW)
        incoming = bt.Message.from_dict(bot, message(raw))
        self.assertEqual(original, incoming.document)
        self.assertEqual(hash(original), hash(incoming.document))
        self.assertEqual(repr(original), repr(incoming.document))
        self.assertEqual(asdict(original), asdict(incoming.document))
        self.assertEqual(asdict(original), {"file_id": "file", "file_unique_id": "stable",
                                          "file_name": "a.pdf", "mime_type": "application/pdf", "file_size": 123})
        self.assertEqual(list(inspect.signature(bt.Document).parameters),
                         ["file_id", "file_unique_id", "file_name", "mime_type", "file_size"])
        self.assertIs(type(incoming.document_thumbnail), bt.PhotoSize)
        self.assertEqual(incoming.document_thumbnail, bt.PhotoSize(**PREVIEW))
        with self.assertRaises(FrozenInstanceError):
            incoming.document_thumbnail.width = 1
        self.assertFalse(bot.mock_calls)

    async def test_native_get_updates_and_send_document_preview_single_explicit_request(self):
        for platform, host in (("bale", "tapi.bale.ai"), ("telegram", "api.telegram.org")):
            with self.subTest(platform=platform):
                calls = []
                raw = {**IDS, "file_name": "report.pdf", "thumbnail": PREVIEW}
                def serve(request):
                    method = request.url.path.rsplit("/", 1)[-1]
                    calls.append((request.url.host, method, json.loads(request.content)))
                    if method == "getUpdates":
                        result = [{"update_id": 7, "message": message(raw)}]
                    else:
                        self.assertEqual(method, "sendDocument")
                        result = message(raw)
                    return httpx.Response(200, json={"ok": True, "result": result})
                async with httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False) as http:
                    bot = bt.Bot("SYNTHETIC", platform=platform, http_client=http)
                    updates = await bot.get_updates(limit=1)
                    incoming = updates[0].message
                    self.assertIsNotNone(incoming)
                    self.assertEqual(incoming.document_thumbnail, bt.PhotoSize(**PREVIEW))
                    self.assertEqual(incoming.media_types, ("document",))
                    self.assertEqual(calls, [(host, "getUpdates", {"limit": 1})])
                    outgoing = await bot.send_document(42, IDS["file_id"])
                    self.assertEqual(outgoing.document_thumbnail, bt.PhotoSize(**PREVIEW))
                    self.assertEqual(calls, [(host, "getUpdates", {"limit": 1}),
                                             (host, "sendDocument", {"chat_id": 42, "document": IDS["file_id"]})])

    def test_missing_or_malformed_preview_preserves_original_attachment(self):
        bot = AsyncMock(spec=bt.Bot)
        for candidate in (None, [], {}, {**PREVIEW, "file_unique_id": ""},
                          {**PREVIEW, "file_id": " "}, {**PREVIEW, "file_id": "bad\ud800"},
                          {**PREVIEW, "file_id": " https://example.invalid/file"},
                          {**PREVIEW, "file_id": "AtTaCh://preview"},
                          {**PREVIEW, "width": True}, {**PREVIEW, "height": -1},
                          {**PREVIEW, "width": 1.5}, {**PREVIEW, "height": "32"},
                          {k: v for k, v in PREVIEW.items() if k != "height"}):
            raw = {**IDS, "file_size": 12, "thumbnail": candidate}
            incoming = bt.Message.from_dict(bot, message(raw))
            self.assertEqual(incoming.document, bt.Document(**IDS, file_size=12))
            self.assertIsNone(incoming.document_thumbnail)
            self.assertIs(incoming.raw["document"], raw)
            self.assertEqual(incoming.media_types, ("document",))
        self.assertIsNone(bt.Message.from_dict(bot, message(IDS)).document_thumbnail)
        self.assertIsNone(bt.Message.from_dict(bot, message({"thumbnail": PREVIEW})).document_thumbnail)
        self.assertIsNone(bt.Message.from_dict(bot, message({"file_id": "https://example.invalid/no", "file_unique_id": "u",
                                                             "thumbnail": PREVIEW})).document_thumbnail)
        self.assertIsNone(bt.Message.from_dict(bot, {"message_id": 9, "chat": {"id": 42},
                                                     "animation": {"thumbnail": PREVIEW}}).document_thumbnail)
        self.assertFalse(bot.mock_calls)

    def test_optional_size_uses_existing_photosize_semantics_and_no_raw_reference(self):
        bot = AsyncMock(spec=bt.Bot)
        for size, expected in ((None, None), (False, None), (-1, None), ("42", None),
                               (0, 0), (2**40, 2**40)):
            raw = {**PREVIEW, "file_size": size, "width": 0, "future": "unknown"}
            received = bt.Message.from_dict(bot, message({**IDS, "thumbnail": raw}))
            preview = received.document_thumbnail
            self.assertEqual(preview.file_size, expected)
            self.assertEqual(preview.width, 0)
            self.assertNotIn("synthetic-preview", repr(preview))
            raw["width"] = 1
            self.assertEqual(preview.width, 0)
            self.assertEqual(received.document_thumbnail.width, 1)
        self.assertFalse(bot.mock_calls)

    async def test_original_download_and_filter_selection_does_not_use_thumbnail(self):
        bot = AsyncMock(spec=bt.Bot)
        bot.download_file.return_value = Path("preview-not-selected.pdf")
        incoming = bt.Message.from_dict(bot, message({**IDS, "thumbnail": PREVIEW}))
        self.assertIsNone(incoming.best_photo)
        self.assertTrue(bt.filters.document.matches(incoming))
        self.assertFalse(bt.filters.photo.matches(incoming))
        self.assertFalse(bot.mock_calls)
        await incoming.download_document("original.pdf", max_size=32)
        bot.download_file.assert_awaited_once_with(IDS["file_id"], "original.pdf", max_size=32)

    def test_legacy_custom_mapping_old_document_path_unchanged(self):
        class ExistingMapping(dict):
            def get(self, key, default=None):
                if key == "thumbnail":
                    raise AssertionError("Legacy adapter had no thumbnail access")
                return super().get(key, default)

        bot = AsyncMock(spec=bt.Bot)
        custom = bt.Message.from_dict(bot, message(ExistingMapping(IDS, thumbnail=PREVIEW)))
        self.assertEqual(custom.document, bt.Document(**IDS))
        self.assertIsNone(custom.document_thumbnail)
        nested = bt.Message.from_dict(bot, message({**IDS, "thumbnail": ExistingMapping(PREVIEW)}))
        self.assertEqual(nested.document, bt.Document(**IDS))
        self.assertIsNone(nested.document_thumbnail)
        self.assertFalse(bot.mock_calls)
