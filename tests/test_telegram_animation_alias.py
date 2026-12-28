"""One real Telegram animation can include one backward-compatible document."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx
import batoon as bt


class TelegramAnimationAliasTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def forbidden(_):
            self.fail("inspection and mock download must not send requests")

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(forbidden), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("1:synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)
        # No real destination is created: use a synthetic temporary directory.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.destination = Path(folder.name) / "fixture"

    def message(self, *, bot=None, document=None, animation=None, **extra):
        ids = {"file_id": "SYNTHETIC_GIF", "file_unique_id": "SYNTHETIC_UNIQUE"}
        return bt.Message.from_dict(bot or self.telegram, {
            "message_id": 11, "date": 1, "chat": {"id": 42, "type": "private"},
            "document": dict(ids, **(document or {})),
            "animation": dict(ids, width=50, height=50, duration=1, **(animation or {})),
            **extra,
        })

    def assert_generic_ambiguous(self, message):
        self.assertIsNone(message.media_file_id())
        self.assertIsNone(message.media_unique_id())
        self.assertIsNone(message.media_file_size())

    async def test_native_matching_pair_single_mock_download_explicit_inventory_unchanged(self):
        message = self.message(document={"file_size": 5}, animation={"file_size": 5}, caption="سلام")
        self.assertEqual(message.media_types, ("document", "animation"))
        self.assertEqual(tuple(item.kind for item in message.inspect_media()), ("document", "animation"))
        self.assertTrue(bt.filters.media_types("document", "animation", exact=True).matches(message))
        self.assertFalse(bt.filters.media_types("animation", exact=True).matches(message))
        self.assertEqual(message.media_file_id(), "SYNTHETIC_GIF")
        self.assertEqual(message.media_unique_id(), "SYNTHETIC_UNIQUE")
        self.assertEqual(message.media_file_size(), 5)
        for kind in ("animation", "document"):
            self.assertEqual(message.media_file_id(kind), "SYNTHETIC_GIF")
            self.assertEqual(message.media_unique_id(kind), "SYNTHETIC_UNIQUE")
            self.assertEqual(message.media_file_size(kind), 5)
        with patch.object(self.telegram, "download_file", new=AsyncMock(return_value=self.destination)) as download:
            result = await message.download_media(self.destination, max_size=100)
            self.assertEqual(result, self.destination)
            download.assert_awaited_once_with("SYNTHETIC_GIF", self.destination, max_size=100)
            download.reset_mock()
            await message.download_media(self.destination, kind="document")
            download.assert_awaited_once_with("SYNTHETIC_GIF", self.destination, max_size=None)
        self.assertFalse(self.destination.exists())

    async def test_mismatch_and_conflicting_size_stay_ambiguous(self):
        for changes in (
            {"document": {"file_id": "DIFFERENT"}},
            {"document": {"file_unique_id": "DIFFERENT"}},
            {"document": {"file_size": 7}, "animation": {"file_size": 5}},
            {"document": {"file_size": -1}},
            {"document": {"file_size": None}},
            {"animation": {"file_size": True}},
            {"animation": {"file_size": "5"}},
        ):
            message = self.message(**changes)
            self.assertEqual(message.media_types, ("document", "animation"))
            self.assert_generic_ambiguous(message)
            with patch.object(self.telegram, "download_file", new=AsyncMock()) as download:
                with self.assertRaisesRegex(ValueError, "multiple media types"):
                    await message.download_media(self.destination)
                download.assert_not_awaited()
            self.assertIsNotNone(message.media_file_id("document"))
            self.assertIsNotNone(message.media_file_id("animation"))

    def test_missing_size_is_never_inferred_from_compatibility_document(self):
        for document, animation, expected in (({}, {}, None), ({"file_size": 5}, {}, None),
                                                ({}, {"file_size": 0}, 0), ({}, {"file_size": 5}, 5)):
            message = self.message(document=document, animation=animation)
            self.assertEqual(message.media_file_id(), "SYNTHETIC_GIF")
            self.assertEqual(message.media_unique_id(), "SYNTHETIC_UNIQUE")
            self.assertEqual(message.media_file_size(), expected)

    async def test_special_context_and_additional_media_markers_fail_closed(self):
        ids = {"file_id": "SYNTHETIC_OTHER", "file_unique_id": "OTHER"}
        for extra in (
            {"photo": [{**ids, "width": 10, "height": 10}]},
            {"audio": None}, {"paid_media": {}}, {"live_photo": None}, {"video_note": {}},
            {"rich_message": {}}, {"story": {}}, {"text": "contradictory"},
            {"business_connection_id": None}, {"guest_query_id": "x"},
            {"direct_messages_topic": {}}, {"ephemeral_message_id": "x"},
            {"chat": {"id": 42, "type": "private", "is_direct_messages": False}},
            {"date": 0}, {"date": True}, {"message_id": 0}, {"chat": {"id": 0, "type": "private"}},
            {"chat": {"id": 42}}, {"message_thread_id": False},
        ):
            message = self.message(**extra)
            self.assert_generic_ambiguous(message)
            with patch.object(self.telegram, "download_file", new=AsyncMock()) as download:
                with self.assertRaisesRegex(ValueError, "multiple media types"):
                    await message.download_media(self.destination)
                download.assert_not_awaited()

    async def test_all_known_other_content_service_markers_and_unknown_fields_stay_ambiguous(self):
        # Official Telegram Bot API Message's other primary content/service
        # fields, plus experimental rich_texts and unknown future metadata.
        fields = (
            "rich_texts", "rich_message", "checklist", "successful_payment",
            "web_app_data", "passport_data", "text", "entities", "link_preview_options",
            "audio", "live_photo", "paid_media", "photo", "sticker", "story", "video",
            "video_note", "voice", "widget", "contact", "dice", "game", "poll", "venue",
            "location", "new_chat_members", "left_chat_member", "chat_owner_left",
            "chat_owner_changed", "new_chat_title", "new_chat_photo", "delete_chat_photo",
            "group_chat_created", "supergroup_chat_created", "channel_chat_created",
            "message_auto_delete_timer_changed", "migrate_to_chat_id", "migrate_from_chat_id",
            "pinned_message", "invoice", "refunded_payment", "users_shared", "chat_shared",
            "gift", "unique_gift", "gift_upgrade_sent", "connected_website", "write_access_allowed",
            "proximity_alert_triggered", "boost_added", "chat_background_set", "checklist_tasks_done",
            "checklist_tasks_added", "community_chat_added", "community_chat_joined",
            "community_chat_removed", "direct_message_price_changed", "forum_topic_created",
            "forum_topic_edited", "forum_topic_closed", "forum_topic_reopened",
            "general_forum_topic_hidden", "general_forum_topic_unhidden", "giveaway_created",
            "giveaway", "giveaway_winners", "giveaway_completed", "managed_bot_created",
            "paid_message_price_changed", "paid_messages_waived", "poll_option_added",
            "poll_option_deleted", "suggested_post_approved", "suggested_post_approval_failed",
            "suggested_post_declined", "suggested_post_paid", "suggested_post_refunded",
            "ton_wallet_transfer", "video_chat_scheduled", "video_chat_started", "video_chat_ended",
            "video_chat_participants_invited", "sender_business_bot", "guest_bot_caller_user",
            "guest_bot_caller_chat", "suggested_post_info", "unknown_future_content",
        )
        for field in fields:
            for marker in (None, {}, False):
                message = self.message(**{field: marker})
                with self.subTest(field=field, marker=marker):
                    self.assert_generic_ambiguous(message)
                    self.assertEqual(message.media_file_id("animation"), "SYNTHETIC_GIF")
                    with patch.object(self.telegram, "download_file", new=AsyncMock()) as download:
                        with self.assertRaisesRegex(ValueError, "multiple media types"):
                            await message.download_media(self.destination)
                        download.assert_not_awaited()

    async def test_exact_caption_bounded_date_and_typed_text_consistency(self):
        base = self.message(caption="سلام 😀")
        self.assertEqual(base.media_file_id(), "SYNTHETIC_GIF")
        for caption in (None, 123, False, [], {"x": 1}, "PRIVATE\ud800"):
            message = self.message(caption=caption)
            self.assert_generic_ambiguous(message)
        for date in (2**63, 2**64, -1, 0, False, 1.0, "1"):
            self.assert_generic_ambiguous(self.message(date=date))
        for text in ("contradictory typed text", "", 0, False):
            altered = replace(base, text=text)
            self.assert_generic_ambiguous(altered)
            with patch.object(self.telegram, "download_file", new=AsyncMock()) as download:
                with self.assertRaisesRegex(ValueError, "multiple media types"):
                    await altered.download_media(self.destination)
                download.assert_not_awaited()
        for caption in ("", " ", "سلام 😀"):
            valid = self.message(caption=caption, date=2**63-1,
                                 reply_markup={"inline_keyboard": []}, caption_entities=[],
                                 has_media_spoiler=True, edit_date=2)
            self.assertEqual(valid.media_file_id(), "SYNTHETIC_GIF")
            self.assertEqual(valid.media_unique_id(), "SYNTHETIC_UNIQUE")
            with patch.object(self.telegram, "download_file", new=AsyncMock(return_value=self.destination)) as download:
                await valid.download_media(self.destination)
                download.assert_awaited_once()

    async def test_structural_subclass_and_malformed_native_wire_unchanged(self):
        class TelegramAdapter(bt.Bot):
            pass

        custom = TelegramAdapter("1:synthetic", platform="telegram", http_client=self.http)
        message = self.message(bot=custom)
        self.assert_generic_ambiguous(message)
        with patch.object(custom, "download_file", new=AsyncMock()) as download:
            with self.assertRaisesRegex(ValueError, "multiple media types"):
                await message.download_media(self.destination)
            download.assert_not_awaited()

        class CustomText(str):
            pass

        class CustomDict(dict):
            pass

        ids = {"file_id": "SYNTHETIC_GIF", "file_unique_id": "SYNTHETIC_UNIQUE"}
        for raw in (
            CustomDict(ids), {**ids, 3: "bad key"},
            {**ids, "file_id": CustomText("SYNTHETIC_GIF")},
            {**ids, "file_unique_id": CustomText("SYNTHETIC_UNIQUE")},
        ):
            message = self.message()
            message.raw["document"] = raw
            self.assert_generic_ambiguous(message)

    def test_unusable_sibling_keeps_existing_single_usable_rule(self):
        # The alias is not used when an existing inventory reports only one
        # usable attachment. Preserve old behavior rather than infer an alias.
        for invalid in ("", " ", None, True, "PRIVATE\ud800"):
            message = self.message(document={"file_id": invalid})
            self.assertEqual(message.media_types, ("animation",))
            self.assertEqual(message.media_file_id(), "SYNTHETIC_GIF")
            self.assertEqual(message.media_unique_id(), "SYNTHETIC_UNIQUE")
        other = self.message()
        other.raw["animation"] = {}
        self.assertEqual(other.media_types, ("document",))
        self.assertEqual(other.media_file_id(), "SYNTHETIC_GIF")
        self.assertEqual(other.media_unique_id(), "SYNTHETIC_UNIQUE")
