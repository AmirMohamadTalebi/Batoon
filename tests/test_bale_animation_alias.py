"""Bale documents the same compatibility document, with its own wire schema."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx
import batoon as bt


class BaleAnimationAliasTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def forbidden(_):
            self.fail("inspection and mock download must not send requests")

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(forbidden), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bale = bt.Bot("synthetic", http_client=self.http)
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.destination = Path(self.folder.name) / "fixture"

    def message(self, *, bot=None, document=None, animation=None, **extra):
        ids = {"file_id": "SYNTHETIC_GIF", "file_unique_id": "SYNTHETIC_UNIQUE"}
        return bt.Message.from_dict(bot or self.bale, {
            "message_id": 11, "date": 1, "chat": {"id": 42, "type": "private"},
            "document": dict(ids, **(document or {})),
            "animation": dict(ids, width=50, height=50, duration=1, **(animation or {})),
            **extra,
        })

    def assert_ambiguous(self, message):
        self.assertIsNone(message.media_file_id())
        self.assertIsNone(message.media_unique_id())
        self.assertIsNone(message.media_file_size())
        self.assertIsNotNone(message.media_file_id("document"))
        self.assertIsNotNone(message.media_file_id("animation"))

    async def test_native_bale_full_ordinary_compatibility_pair_and_explicit_inventory(self):
        for chat_type in ("private", "group", "channel"):
            message = self.message(
                chat={"id": -42 if chat_type != "private" else 42, "type": chat_type},
                document={"file_size": 5}, animation={"file_size": 5}, caption="سلام",
                forward_from={"id": 7}, forward_from_chat={"id": -7, "type": "channel"},
                forward_from_message_id=9, forward_date=1, message_thread_id=3,
                reply_to_message={"message_id": 10, "chat": {"id": 42, "type": "private"}},
                reply_markup={"inline_keyboard": []},
            )
            self.assertEqual(message.media_types, ("document", "animation"))
            self.assertTrue(bt.filters.media_types("document", "animation", exact=True).matches(message))
            self.assertEqual(tuple(item.kind for item in message.inspect_media()), ("document", "animation"))
            self.assertEqual(message.media_file_id(), "SYNTHETIC_GIF")
            self.assertEqual(message.media_unique_id(), "SYNTHETIC_UNIQUE")
            self.assertEqual(message.media_file_size(), 5)
            with patch.object(self.bale, "download_file", new=AsyncMock(return_value=self.destination)) as download:
                self.assertEqual(await message.download_media(self.destination, max_size=100), self.destination)
                download.assert_awaited_once_with("SYNTHETIC_GIF", self.destination, max_size=100)
                download.reset_mock()
                await message.download_media(self.destination, kind="document")
                download.assert_awaited_once_with("SYNTHETIC_GIF", self.destination, max_size=None)
        self.assertFalse(self.destination.exists())

    def test_native_bale_missing_sizes_and_existing_single_attachment(self):
        for document, animation, expected in (({}, {}, None), ({"file_size": 5}, {}, None),
                                                ({}, {"file_size": 0}, 0), ({}, {"file_size": 5}, 5),
                                                ({}, {"file_size": 2**52-1}, 2**52-1)):
            message = self.message(document=document, animation=animation)
            self.assertEqual(message.media_file_id(), "SYNTHETIC_GIF")
            self.assertEqual(message.media_unique_id(), "SYNTHETIC_UNIQUE")
            self.assertEqual(message.media_file_size(), expected)
        message = self.message(document={"file_id": ""})
        self.assertEqual(message.media_types, ("animation",))
        self.assertEqual(message.media_file_id(), "SYNTHETIC_GIF")

    async def test_incomplete_or_conflicting_bale_coordinates_context_and_content(self):
        for extra in (
            {"chat": {"id": 42}}, {"chat": {"id": 0, "type": "private"}},
            {"chat": {"id": 2**52, "type": "private"}},
            {"chat": {"id": 42, "type": "supergroup"}},
            {"chat": {"id": 42, "type": "private", "is_direct_messages": False}},
            {"message_id": 0}, {"message_id": True}, {"message_id": 2**63},
            {"date": 0}, {"date": True}, {"date": 2**63}, {"date": "1"},
            {"message_thread_id": None}, {"message_thread_id": 0}, {"message_thread_id": True},
            {"message_thread_id": 2**63}, {"caption": False}, {"caption": None},
            {"caption": "PRIVATE\ud800"}, {"text": "conflict"}, {"rich_texts": {}},
            {"successful_payment": {}}, {"forum_topic_created": {}},
            {"web_app_data": {}}, {"unknown_future": False}, {"voice": {}},
            {"business_connection_id": None}, {"guest_query_id": None},
            {"direct_messages_topic": {}}, {"is_topic_message": True},
        ):
            message = self.message(**extra)
            self.assert_ambiguous(message)
            with patch.object(self.bale, "download_file", new=AsyncMock()) as download:
                with self.assertRaisesRegex(ValueError, "multiple media types"):
                    await message.download_media(self.destination)
                download.assert_not_awaited()
        exact = self.message()
        for changed in (
            replace(exact, text="typed contradiction"),
            replace(exact, message_id=12),
            replace(exact, chat=bt.Chat(id=99, type="private")),
            replace(exact, chat=bt.Chat(id=42, type="group")),
        ):
            self.assert_ambiguous(changed)
        for key in ("chat", "date", "message_id"):
            message = self.message()
            message.raw.pop(key)
            self.assert_ambiguous(message)

    def test_mismatch_and_malformed_pair_never_guess(self):
        class CustomText(str):
            pass
        for changes in (
            {"document": {"file_id": "DIFFERENT"}},
            {"animation": {"file_unique_id": "DIFFERENT"}},
            {"animation": {"file_size": -1}},
            {"animation": {"file_size": 2**52}},
            {"animation": {"file_size": None}},
            {"document": {"file_size": 1}, "animation": {"file_size": 2}},
            {"document": {"file_id": CustomText("SYNTHETIC_GIF")}},
            {"document": {"file_unique_id": CustomText("SYNTHETIC_UNIQUE")}},
        ):
            self.assert_ambiguous(self.message(**changes))
        message = self.message()
        message.raw[3] = None
        self.assert_ambiguous(message)

    async def test_custom_bale_adapters_keep_old_ambiguous_result(self):
        class CustomBot(bt.Bot):
            pass
        for bot in (AsyncMock(spec=bt.Bot), CustomBot("synthetic", http_client=self.http)):
            message = self.message(bot=bot)
            self.assert_ambiguous(message)
            with patch.object(bot, "download_file", new=AsyncMock()) as download:
                with self.assertRaisesRegex(ValueError, "multiple media types"):
                    await message.download_media(self.destination)
                download.assert_not_awaited()
