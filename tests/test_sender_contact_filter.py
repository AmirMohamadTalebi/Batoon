"""Deferred offline regressions for the reported sender/contact ID filter."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


def card(user_id=82):
    return {"phone_number": "SYNTHETIC-CONTACT", "first_name": "Synthetic", "user_id": user_id}


def event(**fields):
    return {"update_id": 41, "message": {"message_id": 71, "chat": {"id": 82}, **fields}}


class SenderContactFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot, event(**fields)["message"])

    def test_exact_reported_id_equality_only(self):
        f = bt.filters
        for user_id in (0, 7, -9, 2**53 + 17):
            raw = card(user_id)
            message = self.message(contact=raw, **{"from": {"id": user_id}})
            self.assertTrue(f.contact.matches(message))
            self.assertTrue(f.sender_contact.matches(message))
            self.assertIs(message.raw["contact"], raw)
            self.assertNotIn("SYNTHETIC-CONTACT", repr(f.sender_contact))
        self.assertFalse(f.sender_contact.matches(self.message(contact=card(83), **{"from": {"id": 82}})))
        self.assertFalse(f.sender_contact.matches(self.message(contact=card(82))))  # destination chat is not sender
        self.assertEqual(self.bot.mock_calls, [])

    def test_missing_other_and_malformed_sender_or_contact_id(self):
        f = bt.filters
        for invalid in (None, True, False, "82", 82.0, {}, []):
            self.assertFalse(f.sender_contact.matches(self.message(contact=card(82), **{"from": {"id": invalid}})))
            message = self.message(contact=card(invalid), **{"from": {"id": 82}})
            self.assertTrue(f.contact.matches(message))
            self.assertFalse(f.sender_contact.matches(message))
        incomplete = {"phone_number": "SYNTHETIC-CONTACT", "first_name": "Synthetic"}
        message = self.message(contact=incomplete, **{"from": {"id": 82}})
        self.assertTrue(f.contact.matches(message))
        self.assertFalse(f.sender_contact.matches(message))
        for malformed in (None, [], {}, {"phone_number": True, "first_name": "Synthetic", "user_id": 82},
                          {"phone_number": "SYNTHETIC-CONTACT", "first_name": False, "user_id": 82}):
            self.assertFalse(f.sender_contact.matches(self.message(contact=malformed, **{"from": {"id": 82}})))

    def test_exact_numeric_ids_even_on_custom_typed_accessors(self):
        class CustomMessage(bt.Message):
            @property
            def sender_id(self):
                return True

            @property
            def contact(self):
                return bt.Contact("SYNTHETIC-CONTACT", "Synthetic", user_id=1)

        class CustomContactMessage(bt.Message):
            @property
            def sender_id(self):
                return 1

            @property
            def contact(self):
                return bt.Contact("SYNTHETIC-CONTACT", "Synthetic", user_id=True)

        for cls in (CustomMessage, CustomContactMessage):
            msg = cls(71, bt.Chat(82), None, {}, self.bot)
            self.assertFalse(bt.filters.sender_contact.matches(msg))
        self.assertEqual(self.bot.mock_calls, [])

    def test_anonymous_sender_chat_cannot_fallback_to_user(self):
        f = bt.filters
        for sender_chat in ({"id": 82}, {"id": False}, {}, False, "malformed"):
            message = self.message(contact=card(), sender_chat=sender_chat, **{"from": {"id": 82}})
            self.assertTrue(f.contact.matches(message))
            self.assertFalse(f.sender_contact.matches(message))
        message = self.message(contact=card(), sender_chat=None, **{"from": {"id": 82}})
        self.assertTrue(f.sender_contact.matches(message))

    def test_known_nonnull_forward_metadata_rejects_even_malformed_or_opaque(self):
        f = bt.filters
        markers = (
            ("forward_from", {"id": 82}), ("forward_from_chat", {"id": 82}),
            ("forward_from_message_id", 0), ("forward_date", 0),
            ("forward_origin", {"type": "opaque"}),
        )
        for field, value in markers:
            for marker in (value, False, {}, "", []):
                raw = card()
                message = self.message(contact=raw, **{"from": {"id": 82}, field: marker})
                self.assertTrue(f.contact.matches(message))
                self.assertFalse(f.sender_contact.matches(message))
                self.assertIs(message.raw[field], marker)
                self.assertIs(message.raw["contact"], raw)
        fields = {name: None for name, _ in markers}
        self.assertTrue(f.sender_contact.matches(self.message(contact=card(), **{"from": {"id": 82}, **fields})))
        self.assertEqual(self.bot.mock_calls, [])

    def test_no_inference_from_attached_reply_or_phone_text(self):
        f = bt.filters
        reply = event(contact=card(), **{"from": {"id": 82}})["message"]
        message = self.message(contact=card(), reply_to_message=reply)
        self.assertFalse(f.sender_contact.matches(message))
        message = self.message(reply_to_message=reply, **{"from": {"id": 82}})
        self.assertFalse(f.sender_contact.matches(message))
        # The filter makes no phone formatting, label, user or prompt policy.
        matching = self.message(contact={**card(), "phone_number": "", "first_name": ""},
                                **{"from": {"id": 82, "is_bot": True}})
        self.assertTrue(f.sender_contact.matches(matching))

    async def test_onboarding_route_composes_with_chat_scope_and_falls_back(self):
        f = bt.filters
        handler, other_contact, fallback = AsyncMock(), AsyncMock(), AsyncMock()
        self.app.on_message(f.sender_contact & f.chat_id(82))(handler)
        self.app.on_message(f.contact)(other_contact)
        self.app.on_message(fallback)
        for raw in (
            event(contact=card(83), **{"from": {"id": 82}}),
            event(contact=card(), forward_date=0, **{"from": {"id": 82}}),
            event(contact=card(), sender_chat={"id": 82}, **{"from": {"id": 82}}),
        ):
            await self.app.dispatch(raw)
        handler.assert_not_called()
        self.assertEqual(other_contact.await_count, 3)
        await self.app.dispatch(event(contact=card(), **{"from": {"id": 82}}))
        handler.assert_awaited_once()
        self.assertEqual(handler.await_args.args[0].contact.user_id, 82)
        await self.app.dispatch(event(text="synthetic plain message"))
        fallback.assert_awaited_once()
        self.assertEqual(self.bot.mock_calls, [])


    def test_sender_contact_requires_utf8_while_presence_unchanged(self):
        for field in ("phone_number", "first_name"):
            raw = {**card(), field: "PRIVATE\ud800"}
            message = self.message(contact=raw, **{"from": {"id": 82}})
            self.assertTrue(bt.filters.contact.matches(message))
            self.assertFalse(bt.filters.sender_contact.matches(message))
            self.assertIs(message.raw["contact"], raw)
        for raw in ({**card(), "last_name": "PRIVATE\ud800"},
                    {**card(), "first_name": "", "phone_number": ""},
                    {**card(), "first_name": "نام", "phone_number": "۱۲۳"}):
            message = self.message(contact=raw, **{"from": {"id": 82}})
            self.assertTrue(bt.filters.sender_contact.matches(message))
        self.assertEqual(self.bot.mock_calls, [])

if __name__ == "__main__":
    unittest.main()
