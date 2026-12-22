"""Offline public API tests for sending cards and static map points."""
import json
import unittest

import httpx

import batoon as bt


class SendContactLocationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []

        def handle(request: httpx.Request):
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.headers["content-type"], "application/json")
            self.calls.append((
                request.url.path.rsplit("/", 1)[-1],
                json.loads(request.content),
            ))
            return httpx.Response(200, json=self.response)

        self.response = {"ok": True, "result": {"message_id": 19, "chat": {"id": 42}}}
        client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        self.addAsyncCleanup(client.aclose)
        self.bot = bt.Bot("synthetic-token", http_client=client)

    async def test_contact_preserves_number_prefixes_and_omits_optional_fields(self):
        for number in ("00000000000", "+00000000000", 42):
            with self.subTest(number=number):
                result = await self.bot.send_contact(42, number, "نمونه")
                self.assertIsInstance(result, bt.Message)
                self.assertEqual(result.message_id, 19)
                self.assertEqual(self.calls[-1], ("sendContact", {
                    "chat_id": 42, "phone_number": number, "first_name": "نمونه",
                }))
                self.assertIs(type(self.calls[-1][1]["phone_number"]), type(number))

    async def test_contact_explicit_options_and_reply_keyboard(self):
        menu = bt.ReplyKeyboardMarkup().row("راهنما")
        await self.bot.send_contact(
            "@example", "0000", "پشتیبانی", last_name="آموزش",
            reply_to_message_id=7, reply_markup=menu,
        )
        self.assertEqual(self.calls, [("sendContact", {
            "chat_id": "@example", "phone_number": "0000", "first_name": "پشتیبانی",
            "last_name": "آموزش", "reply_to_message_id": 7,
            "reply_markup": {"keyboard": [["راهنما"]]},
        })])

    async def test_location_order_accuracy_and_reply_keyboard_removal(self):
        result = await self.bot.send_location(
            42, 35.7, 51.4, horizontal_accuracy=0,
            reply_to_message_id=7, reply_markup=bt.ReplyKeyboardRemove(),
        )
        self.assertIsInstance(result, bt.Message)
        self.assertEqual(result.chat.id, 42)
        self.assertEqual(self.calls, [("sendLocation", {
            "chat_id": 42, "latitude": 35.7, "longitude": 51.4,
            "horizontal_accuracy": 0, "reply_to_message_id": 7,
            "reply_markup": {"remove_keyboard": True},
        })])

    async def test_returned_message_can_reply_through_the_same_bot(self):
        sent = await self.bot.send_contact(42, "0000", "نمونه")
        await sent.reply("توضیحات")
        self.assertEqual(self.calls[-1], ("sendMessage", {
            "chat_id": 42, "text": "توضیحات", "reply_to_message_id": 19,
        }))

    async def test_location_bounds_and_other_markup_types(self):
        inline = bt.InlineKeyboard().row(bt.InlineButton.callback("راهنما", "help"))
        raw = {"keyboard": [["راهنما"]]}
        await self.bot.send_location(42, -90, 180, horizontal_accuracy=1500, reply_markup=inline)
        await self.bot.send_location(42, 90, -180, reply_markup=raw)
        await self.bot.send_location(42, 0, 0)
        self.assertEqual(self.calls, [
            ("sendLocation", {
                "chat_id": 42, "latitude": -90, "longitude": 180, "horizontal_accuracy": 1500,
                "reply_markup": inline.to_dict(),
            }),
            ("sendLocation", {"chat_id": 42, "latitude": 90, "longitude": -180, "reply_markup": raw}),
            ("sendLocation", {"chat_id": 42, "latitude": 0, "longitude": 0}),
        ])
        self.assertEqual(raw, {"keyboard": [["راهنما"]]})

    async def test_bad_contacts_are_rejected_before_transport(self):
        for number in (True, 1.5, None):
            with self.subTest(number=number), self.assertRaisesRegex(TypeError, "phone_number"):
                await self.bot.send_contact(42, number, "نمونه")
        for number in ("", " \n", 0, -1):
            with self.subTest(number=number), self.assertRaisesRegex(ValueError, "phone_number"):
                await self.bot.send_contact(42, number, "نمونه")
        with self.assertRaisesRegex(ValueError, "first_name"):
            await self.bot.send_contact(42, "0000", " \n")
        with self.assertRaisesRegex(TypeError, "first_name"):
            await self.bot.send_contact(42, "0000", 7)
        with self.assertRaisesRegex(TypeError, "last_name"):
            await self.bot.send_contact(42, "0000", "نمونه", last_name=7)
        self.assertEqual(self.calls, [])

    async def test_bad_locations_are_rejected_before_transport(self):
        for field, lower, upper in [
            ("latitude", -90, 90), ("longitude", -180, 180), ("horizontal_accuracy", 0, 1500),
        ]:
            for value, exception in [
                (True, TypeError), ("0", TypeError), (float("nan"), ValueError),
                (float("inf"), ValueError), (float("-inf"), ValueError),
                (lower - 0.1, ValueError), (upper + 0.1, ValueError),
            ]:
                params = {"latitude": 0, "longitude": 0, field: value}
                with self.subTest(field=field, value=value), self.assertRaisesRegex(exception, field):
                    await self.bot.send_location(42, **params)
        self.assertEqual(self.calls, [])

    async def test_api_rejection_preserved_and_malformed_success_rejected(self):
        self.response = {"ok": False, "error_code": 400, "description": "Synthetic Bad Request"}
        with self.assertRaises(bt.APIError) as caught:
            await self.bot.send_contact(42, "0000", "نمونه")
        self.assertEqual(caught.exception.error_code, 400)

        self.response = {"ok": True, "result": {"message_id": 19}}
        with self.assertRaisesRegex(bt.ResponseError, "sendLocation did not return a message"):
            await self.bot.send_location(42, 0, 0)
