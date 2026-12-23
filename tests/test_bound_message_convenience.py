"""Synthetic transport fixtures for bound sends and edits of attached messages."""

import json
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt
from test_offline_network import block_external_network


class BoundMessageConvenienceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.edit_result = True

        def transport(request):
            method = request.url.path.rsplit("/", 1)[-1]
            params = json.loads(request.content)
            self.calls.append((method, params))
            if method == "sendMediaGroup":
                result = [
                    {"message_id": 100 + i, "chat": {"id": params["chat_id"]}}
                    for i, _ in enumerate(params["media"])
                ]
            elif method in {"sendContact", "sendLocation", "sendSticker"}:
                result = {"message_id": 100, "chat": {"id": params["chat_id"]}}
            elif method in {"editMessageText", "editMessageCaption", "editMessageReplyMarkup"}:
                result = self.edit_result
            else:
                self.fail(f"Unexpected API method: {method}")
            return httpx.Response(200, json={"ok": True, "result": result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("SYNTHETIC_BOUND_ONLY", http_client=http)
        self.message = bt.Message.from_dict(self.bot, {"message_id": 9, "chat": {"id": -42}})
        self.album = [bt.AlbumPhoto("media-photo"), bt.AlbumVideo("media-video")]

    async def test_bound_message_actions_require_exact_source_ids_before_client_call(self):
        bot = AsyncMock(spec=bt.Bot)
        for chat_id, message_id in (("@wrong", 9), ("-42", 9), (False, 9), (-42, "9"), (-42, True)):
            message = bt.Message.from_dict(bot, {"message_id": message_id, "chat": {"id": chat_id}})
            for action, args in (
                (message.delete, ()), (message.pin, ()), (message.unpin, ()),
                (message.forward_to, ("@destination",)), (message.copy_to, (42,)),
            ):
                with self.subTest(chat_type=type(chat_id), message_type=type(message_id), action=action.__name__):
                    with self.assertRaisesRegex(TypeError, "integer (chat|message) ID"):
                        await action(*args)
        self.assertFalse(bot.mock_calls)

        message = bt.Message.from_dict(bot, {"message_id": 9, "chat": {"id": -42}})
        await message.delete()
        await message.pin()
        await message.unpin()
        await message.forward_to("@destination")
        await message.copy_to(42)
        bot.delete_message.assert_awaited_once_with(-42, 9)
        bot.pin_chat_message.assert_awaited_once_with(-42, 9)
        bot.unpin_chat_message.assert_awaited_once_with(-42, 9)
        bot.forward_message.assert_awaited_once_with("@destination", -42, 9)
        bot.copy_message.assert_awaited_once_with(42, -42, 9)
        self.assertFalse(self.calls)

    async def test_bound_sends_keep_chat_quotes_options_and_album_order(self):
        keyboard = bt.ReplyKeyboardMarkup().row("امکانات")
        self.assertIsInstance(await self.message.answer_contact("+0000000", "نمونه"), bt.Message)
        self.assertIsInstance(await self.message.reply_contact(
            "0012345", "نمونه", last_name="تست", reply_markup=keyboard,
        ), bt.Message)
        await self.message.answer_location(35.7, 51.4)
        await self.message.reply_location(35.7, 51.4, horizontal_accuracy=10)
        self.assertEqual([msg.message_id for msg in await self.message.answer_media_group(self.album)], [100, 101])
        self.assertEqual([msg.message_id for msg in await self.message.reply_media_group(self.album)], [100, 101])
        await self.message.answer_sticker("sticker-id")
        album_params = {"chat_id": -42, "media": [
            {"type": "photo", "media": "media-photo"}, {"type": "video", "media": "media-video"},
        ]}
        self.assertEqual(self.calls, [
            ("sendContact", {"chat_id": -42, "phone_number": "+0000000", "first_name": "نمونه"}),
            ("sendContact", {"chat_id": -42, "phone_number": "0012345", "first_name": "نمونه",
                             "last_name": "تست", "reply_markup": {"keyboard": [["امکانات"]]},
                             "reply_to_message_id": 9}),
            ("sendLocation", {"chat_id": -42, "latitude": 35.7, "longitude": 51.4}),
            ("sendLocation", {"chat_id": -42, "latitude": 35.7, "longitude": 51.4,
                              "horizontal_accuracy": 10, "reply_to_message_id": 9}),
            ("sendMediaGroup", album_params),
            ("sendMediaGroup", {**album_params, "reply_to_message_id": 9}),
            ("sendSticker", {"chat_id": -42, "sticker": "sticker-id"}),
        ])

    async def test_topic_bound_helpers_never_fall_back_to_the_main_chat(self):
        self.message.raw["message_thread_id"] = 8
        for method, args in (
            (self.message.answer_contact, ("000", "نمونه")),
            (self.message.reply_contact, ("000", "نمونه")),
            (self.message.answer_location, (0, 0)),
            (self.message.reply_location, (0, 0)),
            (self.message.answer_media_group, (self.album,)),
            (self.message.reply_media_group, (self.album,)),
            (self.message.answer_sticker, ("sticker-id",)),
        ):
            with self.subTest(method=method.__name__), self.assertRaisesRegex(ValueError, "topic"):
                await method(*args)
        self.assertEqual(self.calls, [])

    async def test_callback_edits_attached_message_once_and_keeps_keyboard_semantics(self):
        markup = {"inline_keyboard": [[{"text": "آزمون", "callback_data": "old"}]]}
        raw = {"id": "private-id", "data": "private-data", "from": {"id": 71}, "message": {
            "message_id": 10, "chat": {"id": -25}, "future_wire_field": {"exists": True},
            "reply_markup": markup,
        }}
        callback = bt.CallbackQuery.from_dict(self.bot, raw)
        self.assertEqual((callback.chat_id, callback.message_id, callback.sender.id), (-25, 10, 71))
        self.assertIs(callback.message.raw, raw["message"])
        self.assertNotIn("private-id", repr(callback))
        self.assertNotIn("private-data", repr(callback))

        self.assertIs(await callback.edit_text("changed", parse_mode="HTML"), True)
        self.edit_result = False
        self.assertIs(await callback.edit_caption("not changed", reply_markup=None), False)
        self.assertEqual(callback.message.raw["reply_markup"], markup)
        self.edit_result = {"partial": True}
        self.assertEqual(await callback.edit_reply_markup(None), {"partial": True})
        self.assertEqual(callback.message.raw["reply_markup"], {"inline_keyboard": []})
        self.assertEqual(self.calls, [
            ("editMessageText", {"chat_id": -25, "message_id": 10, "text": "changed", "parse_mode": "HTML",
                                 "reply_markup": markup}),
            ("editMessageCaption", {"chat_id": -25, "message_id": 10, "caption": "not changed",
                                    "reply_markup": {"inline_keyboard": []}}),
            ("editMessageReplyMarkup", {"chat_id": -25, "message_id": 10,
                                        "reply_markup": {"inline_keyboard": []}}),
        ])

    async def test_edits_do_not_fall_back_to_a_different_target(self):
        for attachment in (None, {}, {"message_id": False, "chat": {"id": -1}},
                           {"message_id": 10, "chat": {"id": "-1"}}):
            callback = bt.CallbackQuery.from_dict(self.bot, {
                "id": "synthetic", "inline_message_id": "unused", "message": attachment,
            })
            self.assertEqual((callback.chat_id, callback.message_id), (None, None))
            for method, value in ((callback.edit_text, "new"), (callback.edit_caption, "new"),
                                  (callback.edit_reply_markup, None)):
                with self.subTest(method=method.__name__, attachment=attachment):
                    with self.assertRaisesRegex(ValueError, "attached message"):
                        await method(value)
        valid = bt.CallbackQuery.from_dict(self.bot, {"id": "synthetic", "message": self.message.raw})
        for key in ("chat_id", "message_id", "inline_message_id"):
            with self.assertRaisesRegex(TypeError, "override"):
                await valid.edit_text("new", **{key: 50})
            with self.assertRaisesRegex(TypeError, "override"):
                await valid.edit_caption("new", **{key: 50})
        self.assertEqual(self.calls, [])
