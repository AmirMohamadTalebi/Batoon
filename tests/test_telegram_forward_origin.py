"""Deferred offline fixtures for Telegram's discriminated forwarding metadata."""
import unittest

import httpx
import batoon as bt


class TelegramForwardOriginTests(unittest.IsolatedAsyncioTestCase):
    async def test_reported_origin_variants_and_current_identity_remain_distinct(self):
        def forbidden(request):
            self.fail("Forward origin inspection must not send requests")

        user = {"id": 8, "first_name": "PRIVATE_ORIGINAL", "is_bot": False}
        chat = {"id": -42, "type": "supergroup", "title": "PRIVATE_GROUP"}
        channel = {"id": -84, "type": "channel", "title": "PRIVATE_CHANNEL"}
        cases = (
            ({"type": "user", "date": 5, "sender_user": user}, 8, None, None),
            ({"type": "hidden_user", "date": 6, "sender_user_name": "PRIVATE_HIDDEN"}, None, None, None),
            ({"type": "chat", "date": 7, "sender_chat": chat}, None, -42, None),
            ({"type": "channel", "date": 8, "chat": channel, "message_id": 88}, None, -84, 88),
        )

        async with httpx.AsyncClient(transport=httpx.MockTransport(forbidden), trust_env=False) as http:
            bot = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
            for value, expected_user, expected_chat, expected_message in cases:
                raw = {"message_id": 7, "chat": {"id": 42, "type": "private"},
                       "from": {"id": 19, "first_name": "CURRENT", "is_bot": False},
                       "forward_origin": value, "forward_from": {"id": 61}, "forward_date": 99,
                       "forward_from_chat": {"id": -55}, "forward_from_message_id": 11}
                message = bt.Message.from_dict(bot, raw)
                origin = message.forward_origin
                self.assertIsNotNone(origin)
                self.assertEqual(origin.kind, value["type"])
                self.assertEqual(origin.date, value["date"])
                self.assertEqual(origin.user.id if origin.user else None, expected_user)
                self.assertEqual(origin.chat.id if origin.chat else None, expected_chat)
                self.assertEqual(origin.message_id, expected_message)
                self.assertEqual(message.forward_from, origin.user)
                self.assertEqual(message.forward_from_chat, origin.chat)
                self.assertEqual(message.forward_from_message_id, origin.message_id)
                self.assertEqual(message.forward_date, origin.date)
                self.assertEqual(message.sender_id, 19)
                self.assertTrue(bt.filters.forwarded.matches(message))
                self.assertFalse(bt.filters.no_forward_metadata.matches(message))
                self.assertTrue(bt.filters.sender_id(19).matches(message))
                self.assertFalse(bt.filters.forwarded_from(user_id=61).matches(message))
                self.assertFalse(bt.filters.forwarded_from(chat_id=-55).matches(message))
                if expected_user:
                    self.assertTrue(bt.filters.forwarded_from(user_id=expected_user).matches(message))
                    self.assertFalse(bt.filters.sender_id(expected_user).matches(message))
                if expected_chat:
                    self.assertTrue(bt.filters.forwarded_from(chat_id=expected_chat).matches(message))
                    if expected_message:
                        self.assertTrue(bt.filters.forwarded_from(chat_id=expected_chat, message_id=expected_message).matches(message))
                self.assertNotIn("PRIVATE", repr(origin))
                self.assertIs(raw["forward_origin"], value)

    async def test_malformed_structured_origin_does_not_fall_back_to_legacy(self):
        good_user = {"id": 8, "first_name": "User", "is_bot": False}
        malformed = (
            None, [], {}, {"type": "future", "date": 1},
            {"type": "user", "date": True, "sender_user": good_user},
            {"type": "user", "date": 0, "sender_user": good_user},
            {"type": "user", "date": -1, "sender_user": good_user},
            {"type": "user", "date": 2**63, "sender_user": good_user},
            {"type": "user", "date": 1, "sender_user": {"id": 8}},
            {"type": "user", "date": 1, "sender_user": {**good_user, "id": 0}},
            {"type": "user", "date": 1, "sender_user": {**good_user, "id": True}},
            {"type": "user", "date": 1, "sender_user": {**good_user, "id": 2**52}},
            {"type": "hidden_user", "date": 1, "sender_user_name": ""},
            {"type": "hidden_user", "date": 1, "sender_user_name": "name", "sender_user": good_user},
            {"type": "chat", "date": 1, "sender_chat": {"id": 0, "type": "group"}},
            {"type": "chat", "date": 1, "sender_chat": {"id": -8, "type": "unknown"}},
            {"type": "chat", "date": 1, "sender_chat": {"id": 2**52, "type": "private"}},
            {"type": "chat", "date": 1, "sender_chat": {"id": -(2**52), "type": "supergroup"}},
            {"type": "channel", "date": 1, "chat": {"id": -8, "type": "group"}, "message_id": 9},
            {"type": "channel", "date": 1, "chat": {"id": -8, "type": "channel"}, "message_id": 0},
            {"type": "channel", "date": 1, "chat": {"id": -8, "type": "channel"}, "message_id": False},
            {"type": "channel", "date": 1, "chat": {"id": -8, "type": "channel"}, "message_id": 2**63},
            {"type": "channel", "date": 1, "chat": {"id": -(2**52), "type": "channel"}, "message_id": 9},
        )

        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: self.fail("unexpected request")),
                                     trust_env=False) as http:
            bot = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
            for value in malformed:
                raw = {"message_id": 7, "chat": {"id": 42}, "from": {"id": 19, "first_name": "Fixture", "is_bot": False},
                       "forward_origin": value, "forward_from": good_user, "forward_date": 99}
                message = bt.Message.from_dict(bot, raw)
                self.assertIsNone(message.forward_origin)
                self.assertIsNone(message.forward_from)
                self.assertIsNone(message.forward_from_chat)
                self.assertIsNone(message.forward_date)
                self.assertFalse(bt.filters.forwarded.matches(message))
                self.assertFalse(bt.filters.forwarded_from(user_id=8).matches(message))
                self.assertFalse(bt.filters.no_forward_metadata.matches(message))
                self.assertEqual(message.sender_id, 19)

    async def test_bale_legacy_and_telegram_absent_structured_field_keep_legacy_behavior(self):
        raw = {"message_id": 7, "chat": {"id": 42}, "forward_from": {"id": 8}, "forward_date": 0}
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: self.fail("unexpected request")),
                                     trust_env=False) as http:
            bale = bt.Bot("BALE_SYNTHETIC", http_client=http)
            telegram = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
            for bot, value in ((bale, {**raw, "forward_origin": {"type": "future"}}), (telegram, raw)):
                message = bt.Message.from_dict(bot, value)
                self.assertEqual(message.forward_origin, bt.ForwardOrigin(user=bt.User(8), date=0))
                self.assertTrue(bt.filters.forwarded_from(user_id=8).matches(message))

    async def test_untrusted_raw_dict_keys_never_trigger_equality_during_telegram_origin_read(self):
        class HostileKey:
            def __hash__(self):
                return hash("forward_origin")

            def __eq__(self, other):
                raise AssertionError("origin lookup compared a custom key")

        class HostileDict(dict):
            def __iter__(self):
                raise AssertionError("origin lookup iterated custom mapping")

        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: self.fail("unexpected request")),
                                     trust_env=False) as http:
            bot = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
            # Construct the typed Message directly, without invoking unrelated
            # raw message parsing that is not part of this diagnostic.
            for raw in ({HostileKey(): True}, HostileDict(forward_from={"id": 8})):
                message = bt.Message(7, bt.Chat(42), None, raw, bot)
                self.assertIsNone(message.forward_origin)
                self.assertIsNone(message.forward_from)
                self.assertIsNone(message.forward_from_chat)
                self.assertIsNone(message.forward_from_message_id)
                self.assertIsNone(message.forward_date)
                self.assertFalse(bt.filters.forwarded.matches(message))
