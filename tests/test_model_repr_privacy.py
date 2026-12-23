"""Default representations omit sensitive fields without changing their values."""

from dataclasses import asdict
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class ModelReprPrivacyTests(unittest.TestCase):
    def test_file_repr_keeps_size_but_not_paths_or_reusable_identifiers(self):
        raw = {"file_path": "private-root/private-resource.bin", "future": {"private": "preserved"}}
        file = bt.File("private-reusable-file-id", "private-stable-file-id", 87, raw["file_path"], raw)
        self.assertIn("file_size=87", repr(file))
        self.assertNotIn("private-", repr(file))
        self.assertEqual(file.file_id, "private-reusable-file-id")
        self.assertEqual(file.file_unique_id, "private-stable-file-id")
        self.assertEqual(file.file_path, raw["file_path"])
        self.assertIs(file.raw, raw)
        self.assertEqual(asdict(file), {
            "file_id": "private-reusable-file-id", "file_unique_id": "private-stable-file-id",
            "file_size": 87, "file_path": "private-root/private-resource.bin", "raw": raw,
        })

    def test_inbound_photo_document_and_video_repr_keep_sizes_not_reusable_ids_or_names(self):
        bot = AsyncMock(spec=bt.Bot)
        refs = {"file_id": "private-reusable", "file_unique_id": "private-stable", "file_size": 87}
        document = {**refs, "file_name": "private-doc.txt", "mime_type": "text/plain"}
        video = {**refs, "width": 8, "height": 4, "duration": 2,
                 "file_name": "private-video.mp4", "mime_type": "video/mp4"}
        photo = {**refs, "width": 8, "height": 4}
        raw = {"message_id": 8, "chat": {"id": 42}, "photo": [photo], "document": document, "video": video}
        message = bt.Message.from_dict(bot, raw)

        for media, expected in ((message.best_photo, photo), (message.document, document), (message.video, video)):
            with self.subTest(kind=type(media).__name__):
                self.assertNotIn("private-", repr(media))
                self.assertIn("file_size=87", repr(media))
                self.assertEqual(asdict(media), expected)
                self.assertEqual(media.file_id, refs["file_id"])
        self.assertIs(message.raw, raw)
        self.assertEqual(message.media_types, ("photo", "video", "document"))
        self.assertFalse(bot.mock_calls)

    def test_chat_and_full_info_repr_hide_private_names_links_and_photo_identifiers(self):
        raw = {"id": 9081726354, "type": "private", "title": "private-title", "username": "private-username",
               "first_name": "private-first-name", "last_name": "private-last-name", "bio": "private-bio",
               "description": "private-description", "invite_link": "https://example.invalid/private-invite",
               "linked_chat_id": "private-linked-chat", "photo": {
                   "small_file_id": "private-small-file", "small_file_unique_id": "private-small-unique",
                   "big_file_id": "private-large-file", "big_file_unique_id": "private-large-unique",
               }}
        chat = bt.Chat.from_dict(raw)
        full = bt.ChatFullInfo.from_dict(raw)
        for model in (chat, full, full.photo):
            with self.subTest(model=type(model).__name__):
                self.assertNotIn("private-", repr(model))
                self.assertNotIn("9081726354", repr(model))
        self.assertIn("type='private'", repr(chat))
        self.assertIn("type='private'", repr(full))
        self.assertEqual(chat.id, 9081726354)
        self.assertEqual(full.invite_link, raw["invite_link"])
        self.assertEqual(full.photo.small_file_id, raw["photo"]["small_file_id"])
        self.assertIs(full.raw, raw)
        self.assertEqual(asdict(full)["description"], raw["description"])
        self.assertEqual(asdict(full)["photo"], raw["photo"])

    def test_nested_update_repr_does_not_render_message_body_or_chat_identity(self):
        bot = AsyncMock(spec=bt.Bot)
        raw = {"update_id": 9, "message": {
            "message_id": 12, "chat": {"id": -918273645, "type": "group", "title": "private-chat-name"},
            "text": "private-message-body", "entities": [
                {"type": "url", "offset": 0, "length": 7, "url": "https://example.invalid/private-url"},
            ],
        }}
        update = bt.Update.from_dict(bot, raw)
        self.assertEqual(update.kind, "message")
        self.assertIn("message_id=12", repr(update.message))
        self.assertIn("type='group'", repr(update))
        self.assertNotIn("private-", repr(update))
        self.assertNotIn("918273645", repr(update.message))
        self.assertNotIn("private-url", repr(update.message.entities[0]))
        self.assertEqual(update.message.text, raw["message"]["text"])
        self.assertIs(update.message.raw, raw["message"])
        self.assertFalse(bot.mock_calls)
