"""Read-only validation of reported origins and optional private wire fields."""

from dataclasses import FrozenInstanceError
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class ForwardOriginPrivacyTests(unittest.TestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot, {"message_id": 9, "chat": {"id": 42}, **fields})

    def test_explicit_origin_has_no_effect_on_current_sender_and_keeps_raw_fields(self):
        current = {"id": 7, "first_name": "گیرندهٔ فعلی", "is_bot": False}
        original = {"id": 12345678, "first_name": "نام-محرمانه", "username": "secret-user",
                    "is_bot": False, "unrecognized": "kept"}
        original_chat = {"id": -876543, "type": "channel", "title": "کانال-محرمانه"}
        msg = self.message(**{"from": current, "forward_from": original, "forward_from_chat": original_chat,
                            "forward_from_message_id": 33, "forward_date": 1_700_000_001})
        origin = msg.forward_origin
        self.assertIsInstance(origin, bt.ForwardOrigin)
        self.assertEqual((msg.sender.id, origin.user.id, origin.chat.id), (7, 12345678, -876543))
        self.assertIs(origin.user.raw, original)
        self.assertIs(msg.raw["forward_from_chat"], original_chat)
        self.assertEqual((origin.message_id, origin.date), (33, 1_700_000_001))
        self.assertEqual(origin.user, msg.forward_from)
        self.assertEqual(origin.chat, msg.forward_from_chat)
        for private in ("نام-محرمانه", "secret-user", "12345678", "کانال-محرمانه", "876543"):
            self.assertNotIn(private, repr(origin))
            self.assertNotIn(private, repr(origin.user))
        self.assertIn("is_bot=False", repr(origin.user))
        with self.assertRaises(FrozenInstanceError):
            origin.date = 0
        self.assertFalse(self.bot.mock_calls)

    def test_missing_and_malformed_origins_do_not_fall_back_to_current_or_unknown_fields(self):
        invalid_cases = ({}, {"forward_from": {"id": True}}, {"forward_from_chat": {"id": "-42"}},
                         {"forward_from_message_id": False, "forward_date": "1700000000"},
                         {"forward_from_message_id": 1.0, "forward_date": True},
                         {"forward_origin": {"type": "hidden_user", "sender_user_name": "must-not-infer"}})
        for fields in invalid_cases:
            with self.subTest(fields=fields):
                msg = self.message(**{"from": {"id": 7}, "date": 1_700_000_099, **fields})
                self.assertIsNone(msg.forward_origin)
                self.assertIsNone(msg.forward_from_message_id)
                self.assertIsNone(msg.forward_date)
                self.assertEqual(msg.sender.id, 7)
        self.assertFalse(self.bot.mock_calls)

    def test_partial_provenance_preserves_exact_zero_and_omits_malformed_optional_chat_strings(self):
        date_only = self.message(forward_date=0, forward_from_message_id="not-an-id").forward_origin
        self.assertEqual(date_only, bt.ForwardOrigin(date=0))
        channel = self.message(forward_from_chat={"id": -42, "type": "channel", "title": 8},
                               forward_from_message_id=2**53 + 17).forward_origin
        self.assertEqual(channel, bt.ForwardOrigin(chat=bt.Chat(-42, "channel"), message_id=2**53 + 17))
        anonymous = self.message(sender_chat={"id": -5}, **{
            "from": {"id": 7, "is_bot": False}, "forward_from": {"id": 8, "is_bot": False},
        })
        self.assertIsNone(anonymous.sender)
        self.assertEqual(anonymous.forward_origin.user.id, 8)
        self.assertFalse(self.bot.mock_calls)

    def test_full_name_uses_available_name_parts_not_the_username_or_id(self):
        for fields, expected in (
            ({"first_name": "  علی ", "last_name": " احمدی "}, "علی احمدی"),
            ({"first_name": "علی"}, "علی"),
            ({"first_name": " ", "last_name": "احمدی"}, "احمدی"),
            ({"first_name": "\ud800", "last_name": "احمدی"}, "احمدی"),
            ({"first_name": ["invalid"], "last_name": ""}, None),
            ({}, None),
        ):
            with self.subTest(fields=fields):
                raw = {"id": 17, "username": "private-user", **fields}
                user = bt.User.from_dict(raw)
                self.assertEqual(user.full_name, expected)
                self.assertIs(user.raw, raw)
                self.assertNotIn("private-user", repr(user))
        self.assertIsNone(bt.User(42).full_name)

    def test_chat_display_name_prefers_title_and_uses_names_without_guessing(self):
        for fields, expected in (
            ({"type": "group", "title": " گروه تمرین ", "first_name": "Other"}, "گروه تمرین"),
            ({"type": "private", "first_name": "  مریم ", "last_name": "رضایی"}, "مریم رضایی"),
            ({"title": " ", "first_name": "مریم"}, "مریم"),
            ({"title": "\ud800", "last_name": "رضایی"}, "رضایی"),
            ({"title": [], "first_name": " "}, None),
            ({}, None),
        ):
            with self.subTest(fields=fields):
                raw = {"id": 17, "username": "private-chat", **fields}
                for model in (bt.Chat.from_dict(raw), bt.ChatFullInfo.from_dict(raw)):
                    self.assertEqual(model.display_name, expected)
                    self.assertNotIn("private-chat", repr(model))
        self.assertIsNone(bt.Chat(42).display_name)

    def test_user_optional_values_are_not_coerced_and_contact_sharing_does_not_set_sender(self):
        raw = {"id": 10123, "first_name": "", "last_name": ["malformed"], "username": "@opaque",
               "is_bot": 0, "language_code": 1, "has_topics_enabled": False, "can_join_groups": "false"}
        user = bt.User.from_dict(raw)
        self.assertEqual((user.first_name, user.last_name, user.username), ("", None, "@opaque"))
        self.assertEqual((user.is_bot, user.language_code, user.has_topics_enabled, user.can_join_groups),
                         (None, None, False, None))
        self.assertIs(user.raw, raw)
        self.assertNotIn("@opaque", repr(user))
        for invalid in (False, "10123", 10123.0):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(TypeError, "User ID"):
                bt.User.from_dict({"id": invalid})
        card = self.message(contact={"phone_number": "0012345", "first_name": "دوست", "last_name": 12,
                                     "user_id": True})
        self.assertEqual(card.contact, bt.Contact("0012345", "دوست"))
        self.assertIsNone(card.sender)
        self.assertNotIn("0012345", repr(card.contact))
        self.assertEqual(card.raw["contact"]["last_name"], 12)
        self.assertFalse(self.bot.mock_calls)
