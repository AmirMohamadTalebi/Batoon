"""Synthetic payloads only: no network, real contact or precise user location."""
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt
from batoon import filters as f


def payload(field=None, value=None, *, edit=False):
    message = {"message_id": 12, "chat": {"id": 42, "type": "private"}}
    if field is not None:
        message[field] = value
    return {"update_id": 19, "edited_message" if edit else "message": message}


class IncomingDataTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def message(self, name=None, item=None):
        return bt.Update.from_dict(self.bot, payload(name, item)).message

    def test_contact_preserves_phone_string_and_optional_fields(self):
        basic = {"phone_number": "00-SYNTHETIC", "first_name": "Fixture"}
        self.assertEqual(self.message("contact", basic).contact, bt.Contact("00-SYNTHETIC", "Fixture"))
        full = {**basic, "last_name": "Example", "user_id": 17, "unknown": "untouched"}
        msg = self.message("contact", full)
        self.assertIs(msg.raw["contact"], full)
        self.assertEqual(msg.contact, bt.Contact("00-SYNTHETIC", "Fixture", "Example", 17))
        self.assertNotIn("SYNTHETIC", repr(msg.contact))
        malformed = self.message("contact", {**basic, "last_name": 5, "user_id": True}).contact
        self.assertIsNone(malformed.user_id)
        self.assertIsNone(malformed.last_name)

    def test_contact_full_name_uses_only_available_card_names(self):
        for first, last, expected in (
            ("  علی  ", " رضایی ", "علی رضایی"),
            ("علی", None, "علی"),
            ("  ", "رضایی", "رضایی"),
            ("bad\ud800", "رضایی", "رضایی"),
            ("", "  ", None),
        ):
            with self.subTest(expected=expected):
                body = {"message_id": 12, "chat": {"id": 42},
                        "from": {"id": 55, "first_name": "Sender"},
                        "contact": {"phone_number": "00-SYNTHETIC", "first_name": first,
                                    "last_name": last, "user_id": 17}}
                message = bt.Message.from_dict(self.bot, body)
                self.assertEqual(message.contact.full_name, expected)
                self.assertEqual(message.contact.first_name, first)
                self.assertEqual(message.sender.first_name, "Sender")
                self.assertEqual(message.contact.user_id, 17)
                self.assertIs(message.raw, body)
        self.assertFalse(self.bot.mock_calls)

    def test_location_axes_zero_and_bounds(self):
        for lat, lon in ((0, 0), (12.5, -150.25), (90, -180), (-90, 180)):
            msg = self.message("location", {"latitude": lat, "longitude": lon, "extra": True})
            self.assertIsInstance(msg.location, bt.Location)
            self.assertEqual((msg.location.latitude, msg.location.longitude), (lat, lon))
            self.assertTrue(f.location.matches(msg))
        self.assertNotIn("150.25", repr(bt.Location(12.5, -150.25)))

    def test_web_app_payload_is_opaque_and_retains_unknown_raw_fields(self):
        for value in ("", 'not-json', '{"step":"preview"}'):
            obj = {"data": value, "extra": True}
            msg = self.message("web_app_data", obj)
            self.assertEqual(msg.web_app_data, bt.WebAppData(value))
            self.assertIs(msg.raw["web_app_data"], obj)
        self.assertNotIn("preview", repr(msg.web_app_data))

    def test_web_app_payload_rejects_non_utf8_text_without_losing_raw_data(self):
        cases = (("", True), ("  سلام\U0001f600  ", True), ("\ud800", False), ("private\udfff", False))
        for value, valid in cases:
            with self.subTest(valid=valid):
                obj = {"data": value, "extra": True}
                msg = self.message("web_app_data", obj)
                self.assertEqual(msg.web_app_data, bt.WebAppData(value) if valid else None)
                self.assertEqual(f.web_app_data.matches(msg), valid)
                self.assertIs(msg.raw["web_app_data"], obj)
        self.assertFalse(self.bot.mock_calls)

    def test_missing_and_malformed_values_do_not_match(self):
        specs = ((f.contact, "contact", ({}, [], {"phone_number": 123, "first_name": "Example"})),
                 (f.location, "location", (None, {}, {"latitude": True, "longitude": 0},
                    {"latitude": float("nan"), "longitude": 0}, {"latitude": 0, "longitude": 181})),
                 (f.web_app_data, "web_app_data", ("text", {}, {"data": {"step": "stop"}})))
        for condition, field, bad in specs:
            for msg in [self.message(), *(self.message(field, item) for item in bad)]:
                with self.subTest(field=field, raw=repr(msg)):
                    self.assertIsNone(getattr(msg, field))
                    self.assertFalse(condition.matches(msg))

    async def test_service_sender_attribution_agrees_with_state_binding(self):
        def no_http(_):
            self.fail("Reading a service message must not make HTTP requests.")

        received = []
        async with httpx.AsyncClient(transport=httpx.MockTransport(no_http)) as client:
            app = bt.App(bt.Bot("synthetic-test-token", http_client=client))

            @app.on_message(f.new_chat_members)
            async def joined(msg):
                received.append(msg)

            cases = (
                ({}, True, None),
                ({"sender_chat": None}, True, None),
                ({"sender_chat": {"id": -41}}, False, -41),
                ({"sender_chat": {}}, False, None),
                ({"sender_chat": {"id": True}}, False, None),
                ({"sender_chat": False}, False, None),
            )
            for update_id, (extra, is_user, chat_id) in enumerate(cases):
                with self.subTest(extra=extra):
                    body = {"message_id": 3, "chat": {"id": -41}, "from": {"id": 4},
                            "new_chat_members": [{"id": 5}], **extra}
                    await app.dispatch({"update_id": update_id, "message": body})
                    msg = received.pop()
                    self.assertEqual([member.id for member in msg.new_chat_members], [5])
                    self.assertEqual(f.has_sender.matches(msg), is_user)
                    self.assertEqual(f.sender_id(4).matches(msg), is_user)
                    self.assertEqual(msg.sender_chat.id if msg.sender_chat else None, chat_id)
                    self.assertIs(msg.raw["from"], body["from"])
                    if "sender_chat" in extra:
                        self.assertIs(msg.raw["sender_chat"], extra["sender_chat"])
                    if is_user:
                        self.assertEqual(msg.sender.id, 4)
                        self.assertIsInstance(app.state_for(msg), bt.BoundState)
                    else:
                        self.assertIsNone(msg.sender)
                        with self.assertRaisesRegex(ValueError, "not sender_chat"):
                            app.state_for(msg)

    async def test_real_dispatch_routes_only_matching_payloads_on_the_correct_lane(self):
        seen = []
        @self.app.on_message(f.contact & f.chat_type("private"))
        async def contact_received(msg):
            seen.append(("contact", msg.contact.first_name))
        @self.app.on_message(f.location | f.web_app_data)
        async def other_data(msg):
            seen.append(("other", msg.web_app_data.data if msg.web_app_data else msg.location.latitude))
        @self.app.on_edited_message(f.web_app_data)
        async def edited(msg):
            seen.append(("edited", msg.web_app_data.data))
        @self.app.on_message
        async def fallback(msg):
            seen.append(("fallback", None))
        await self.app.dispatch(payload("contact", {"phone_number": "test", "first_name": "Fixture"}))
        await self.app.dispatch(payload("location", {"latitude": 0, "longitude": 0}))
        await self.app.dispatch(payload("web_app_data", {"data": "preview"}))
        await self.app.dispatch(payload("web_app_data", {"data": "changed"}, edit=True))
        await self.app.dispatch(payload("contact", []))
        self.assertEqual(seen, [("contact", "Fixture"), ("other", 0), ("other", "preview"),
                                ("edited", "changed"), ("fallback", None)])
        self.assertFalse(self.bot.mock_calls)
