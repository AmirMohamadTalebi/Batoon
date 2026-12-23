"""Deferred offline regression coverage for typed provenance and attachment filters."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class OriginAndAttachmentFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, **raw):
        return bt.Message(7, bt.Chat(-30, "group"), raw.get("text"), raw, self.bot)

    def test_current_destination_sender_chat_and_forwarded_source_are_separate(self):
        f = bt.filters
        msg = self.message(sender_chat={"id": -40}, **{
            "from": {"id": 8},
            "forward_from_chat": {"id": -50},
            "forward_from_message_id": 17,
        })
        self.assertTrue((f.chat_id(-30) & f.sender_chat_id(-40) & f.has_sender_chat).matches(msg))
        self.assertFalse(f.has_sender.matches(msg))
        self.assertFalse(f.sender_chat_id(-50).matches(msg))
        self.assertFalse(f.sender_chat_id(-30).matches(msg))
        self.assertTrue(f.forwarded_from(chat_id=-50, message_id=17).matches(msg))
        self.assertFalse(f.forwarded_from(chat_id=-40, message_id=17).matches(msg))
        self.assertFalse(f.forwarded_from(chat_id=-50, message_id=18).matches(msg))
        self.assertFalse(f.forwarded_from(user_id=8).matches(msg))

    def test_partial_and_malformed_forward_or_sender_data_is_never_guessed(self):
        f = bt.filters
        empty = self.message(sender_chat={"id": True}, **{
            "from": {"id": 8}, "forward_from": {"id": "8"}, "forward_from_chat": {"id": False},
            "forward_from_message_id": True, "forward_date": "19",
        })
        self.assertFalse(f.forwarded.matches(empty))
        self.assertFalse(f.has_sender.matches(empty))
        self.assertFalse(f.has_sender_chat.matches(empty))
        date_only = self.message(forward_date=0, **{"from": {"id": 8}})
        self.assertTrue(f.forwarded.matches(date_only))
        self.assertFalse(f.forwarded_from(user_id=8).matches(date_only))
        self.assertTrue(f.sender_id(8).matches(date_only))
        origin = self.message(forward_from={"id": 8}, forward_from_chat={"id": -9})
        self.assertTrue(f.forwarded_from(user_id=8, chat_id=-9).matches(origin))
        self.assertFalse(f.forwarded_from(user_id=8, chat_id=-10).matches(origin))

    def test_source_registration_requires_explicit_scope_and_integer_ids(self):
        f = bt.filters
        for kwargs, error in (
            ({}, ValueError), ({"message_id": 7}, ValueError),
            ({"user_id": 8, "message_id": 7}, ValueError), ({"chat_id": False}, TypeError),
            ({"user_id": True}, TypeError), ({"chat_id": -5, "message_id": "7"}, TypeError),
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(error):
                f.forwarded_from(**kwargs)
        with self.assertRaises(TypeError):
            f.sender_chat_id(True)

    def test_attachment_uses_typed_media_instead_of_key_presence(self):
        f = bt.filters
        ids = {"file_id": "synthetic-file", "file_unique_id": "synthetic-unique"}
        geometry = {"width": 20, "height": 10}
        cases = {
            "photo": [{**ids, **geometry}], "video": {**ids, **geometry, "duration": 3},
            "document": ids, "audio": {**ids, "duration": 3}, "voice": {**ids, "duration": 3},
            "animation": {**ids, **geometry, "duration": 3}, "sticker": {**ids, **geometry, "type": "regular"},
        }
        for key, media in cases.items():
            with self.subTest(key=key):
                self.assertTrue(f.has_attachment.matches(self.message(**{key: media})))
                self.assertFalse(f.has_attachment.matches(self.message(**{key: {}})))
        self.assertFalse(f.has_attachment.matches(self.message(photo=[{**ids, "width": False, "height": 7}])))
        non_file = self.message(caption="نمونه", contact={"phone_number": "000", "first_name": "A"},
                                location={"latitude": 1.0, "longitude": 2.0})
        self.assertTrue((f.contact & f.location & f.caption).matches(non_file))
        self.assertFalse(f.has_attachment.matches(non_file))

    async def test_forwarded_attachment_filter_ignores_the_current_sender_chat(self):
        f = bt.filters
        app = bt.App(self.bot)
        inbox, fallback = AsyncMock(), AsyncMock()
        app.on_message(f.forwarded_from(chat_id=-42) & f.has_attachment)(inbox)
        app.on_message(fallback)
        document = {"file_id": "synthetic", "file_unique_id": "synthetic"}
        for index, info in enumerate((
            {"sender_chat": {"id": -42}, "document": document},
            {"forward_from_chat": {"id": -42}, "document": {}},
            {"forward_from_chat": {"id": -42}, "document": document},
        ), 1):
            await app.dispatch({"update_id": index, "message": {
                "message_id": index, "chat": {"id": -30}, **info,
            }})
        inbox.assert_awaited_once()
        self.assertEqual(inbox.await_args.args[0].message_id, 3)
        self.assertEqual(fallback.await_count, 2)
        self.assertEqual(self.bot.mock_calls, [])
